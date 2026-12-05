"""
Клиент для Ozon Seller API.

Официальная документация: https://docs.ozon.ru/api/seller
Авторизация — два заголовка на каждый запрос: Client-Id и Api-Key
(создаются в кабинете: Настройки -> API-ключи, тип "Для личного использования",
роль "Администратор").

ВАЖНО: пути эндпоинтов у Ozon версионируются (v1/v2/v3/v4) и иногда переезжают
на новую версию. Ниже расставлены комментарии "# ENDPOINT" у каждого адреса —
если Ozon вернёт 404/NOT_FOUND, в первую очередь проверяйте актуальный путь
именно в этом месте на docs.ozon.ru/api/seller, а не что-то другое.
"""
import logging
import time
from typing import Dict, List, Optional

import requests

from config import config

logger = logging.getLogger("marketplace-agent.ozon")


class OzonApiError(RuntimeError):
    pass


def _headers() -> Dict[str, str]:
    if not config.ozon_client_id or not config.ozon_api_key:
        raise OzonApiError(
            "OZON_CLIENT_ID / OZON_API_KEY не заданы в .env — без этого нельзя "
            "обращаться к Ozon Seller API. См. README, раздел 'Ozon'."
        )
    return {
        "Client-Id": config.ozon_client_id,
        "Api-Key": config.ozon_api_key,
        "Content-Type": "application/json",
    }


def _post(path: str, payload: dict, retries: int = 3) -> dict:
    from content_manifest import check_ozon_description_write
    check_ozon_description_write(path,payload)
    from ozon_control_guard import prepare_request
    controlled = prepare_request(path, payload, read_prices=get_prices_and_stocks)
    if controlled.payload is None:
        return controlled.finish({})
    payload = controlled.payload
    if controlled.permitted:
        # A recorded intent permits one transport attempt. An uncertain result
        # must be reconciled by a fresh read before a new intent/permit is made.
        if config.ozon_api_base.rstrip("/") != "https://api-seller.ozon.ru":
            raise OzonApiError("Ozon controlled write: unapproved API host")
        retries = 1
    url = f"{config.ozon_api_base}{path}"
    last_error: Optional[Exception] = None
    for attempt in range(1, retries + 1):
        try:
            resp = requests.post(
                url, json=payload, headers=_headers(), timeout=config.request_timeout_seconds,
                **({"allow_redirects": False} if controlled.permitted else {}),
            )
        except requests.RequestException as exc:
            if controlled.permitted:
                raise OzonApiError(
                    f"Ozon controlled write {path}: transport failure; readback required"
                ) from None
            last_error = exc
            logger.warning("Ozon %s: сетевая ошибка (попытка %d/%d): %s", path, attempt, retries, exc)
            time.sleep(2 * attempt)
            continue

        if controlled.permitted and not 200 <= resp.status_code < 300:
            raise OzonApiError(
                f"Ozon controlled write {path}: HTTP {resp.status_code}; readback required"
            )

        if resp.status_code == 429:
            # Ожидание растёт (по умолчанию 6/12/24/48 с, но не меньше Retry-After от Ozon) —
            # иначе при плотном графике запросов все попытки укладываются в одно окно лимита.
            try:
                retry_after = int(resp.headers.get("Retry-After", 0) or 0)
            except ValueError:
                retry_after = 0
            wait = min(60, max(retry_after, 6 * (2 ** (attempt - 1))))
            logger.warning("Ozon %s: превышен лимит запросов (попытка %d/%d), жду %d с", path, attempt, retries, wait)
            time.sleep(wait)
            continue

        if not resp.ok:
            raise OzonApiError(f"Ozon {path} вернул {resp.status_code}: {resp.text[:500]}")

        try:
            return controlled.finish(resp.json())
        except ValueError:
            if controlled.permitted:
                raise OzonApiError(
                    f"Ozon controlled write {path}: invalid response JSON; readback required"
                ) from None
            return {}

    raise OzonApiError(f"Ozon {path}: не удалось получить ответ после {retries} попыток: {last_error}")


def list_products(limit: int = 100) -> List[dict]:
    """
    Полный список товаров продавца (offer_id, product_id) постранично,
    через курсор last_id.
    """
    products: List[dict] = []
    last_id = ""
    while True:
        # ENDPOINT: POST /v3/product/list
        data = _post(
            "/v3/product/list",
            {"filter": {"visibility": "ALL"}, "last_id": last_id, "limit": limit},
        )
        result = data.get("result", {})
        items = result.get("items", [])
        products.extend(items)
        last_id = result.get("last_id", "")
        if not items or not last_id:
            break
    logger.info("Ozon: получено товаров через product/list: %d", len(products))
    return products


def get_prices_and_stocks(offer_ids: List[str]) -> List[dict]:
    """
    Подробная информация по ценам товаров, пачками по 1000 offer_id.
    Проверено напрямую в живой документации docs.ozon.ru 02.09.2026 —
    актуальная версия метода v5 (v1/v4 отключены, поэтому раньше был 404).
    """
    out: List[dict] = []
    chunk = 1000
    for i in range(0, len(offer_ids), chunk):
        batch = offer_ids[i : i + chunk]
        # ENDPOINT: POST /v5/product/info/prices
        data = _post("/v5/product/info/prices", {"filter": {"offer_id": batch}, "limit": len(batch)})
        out.extend(data.get("result", {}).get("items", data.get("items", [])))
    return out


def get_product_names(offer_ids: Optional[List[str]] = None, limit: int = 1000) -> List[dict]:
    """
    Read Ozon product attributes without assuming the bulk filter always works.

    The live endpoint is SINGULAR /v4/product/info/attributes (verified with
    product_id on 2026-11-23). Ozon sometimes responds 404 item not found or
    502 to broad requests even while /v3/product/list is healthy. In that
    case read exact existing numeric product IDs in guarded smaller batches.
    This method only reads products; it never updates catalog/stock/prices.
    """
    path = "/v4/product/info/attributes"
    out: List[dict] = []
    seen: set[str] = set()
    filter_body: Dict[str, object] = {"offer_id": offer_ids} if offer_ids else {"visibility": "ALL"}

    try:
        last_id = ""
        while True:
            # Do not send 'sort_dir': some live accounts reject a sorted bulk request.
            data = _post(path, {"filter": filter_body, "last_id": last_id,
                                "limit": min(max(limit, 1), 100)})
            rows = data.get("result", [])
            if not isinstance(rows, list):
                raise OzonApiError("Unexpected Ozon attributes response shape")
            for row in rows:
                key = str(row.get("offer_id") or row.get("id") or "")
                if key not in seen:
                    seen.add(key)
                    out.append(row)
            following = str(data.get("last_id") or "")
            if not rows or not following or following == last_id:
                break
            last_id = following
        return out
    except OzonApiError as exc:
        logger.warning("Ozon bulk attributes failed; retrying exact product IDs: %s", str(exc)[:140])

    # The official listing endpoint is separately verified and returns IDs.
    catalog = list_products(limit=100)
    ids = [int(row["product_id"]) for row in catalog
           if row.get("product_id") and (not offer_ids or str(row.get("offer_id")) in offer_ids)]
    if not ids:
        return []

    def read_exact(product_ids: List[int]) -> None:
        if not product_ids:
            return
        try:
            data = _post(path, {"filter": {"product_id": product_ids},
                                "limit": max(1, min(100, len(product_ids)))}, retries=2)
            rows = data.get("result", [])
            if not isinstance(rows, list):
                raise OzonApiError("Unexpected exact-product attributes response shape")
            for row in rows:
                key = str(row.get("offer_id") or row.get("id") or "")
                if key not in seen:
                    seen.add(key)
                    out.append(row)
        except OzonApiError as exc:
            if len(product_ids) == 1:
                logger.warning("Skip unreadable Ozon product ID %s: %s", product_ids[0], str(exc)[:130])
                return
            mid = len(product_ids) // 2
            read_exact(product_ids[:mid])
            read_exact(product_ids[mid:])

    for i in range(0, len(ids), 20):
        read_exact(ids[i:i + 20])
    if not out:
        raise OzonApiError("Ozon attributes unavailable for all existing product IDs")
    logger.info("Ozon attributes read for %d items", len(out))
    return out


def get_warehouses() -> List[dict]:
    """
    Список складов продавца (FBS) — оттуда берётся warehouse_id, без
    которого update_stocks не работает (см. его докстринг).

    ДВА "документированных" метода подряд оказались на практике мёртвыми —
    и /v1/warehouse/list, и предложенная взамен /v1/delivery-method/list
    отдают 400 "obsolete method cannot be used" на живом запуске
    10.09.2026, хотя оба числятся текущими в docs.ozon.ru (документация,
    похоже, отстаёт от реального состояния API в этом кабинете). Поэтому
    вместо угадывания ещё одного "правильного" эндпоинта warehouse_id
    достаётся из УЖЕ проверенного рабочего места — заказов FBS
    (/v3/posting/fbs/list, тот же метод, что использует stock_sync.py и
    успешно отработал в этом кабинете): у каждого posting есть свой
    warehouse_id (с каким складом отгружался заказ), это ровно то, что
    нужно для update_stocks. Смотрим широкое окно (последние 180 дней),
    чтобы почти наверняка зацепить хотя бы один FBS-заказ.

    Если за 180 дней вообще не было ни одного FBS-заказа (только FBO, или
    магазин совсем новый) — список будет пустым; тогда warehouse_id узнать
    неоткуда через API, нужно смотреть в личном кабинете Ozon
    (Настройки -> Схемы работы -> склады FBS) и вписать id вручную.
    """
    import datetime

    to_dt = datetime.datetime.utcnow()
    since_dt = to_dt - datetime.timedelta(days=180)
    postings = get_fbs_orders_since(
        since_dt.strftime("%Y-%m-%dT%H:%M:%SZ"), to_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    )

    by_warehouse: Dict[int, dict] = {}
    for p in postings:
        wid = p.get("warehouse_id") or (p.get("delivery_method") or {}).get("warehouse_id")
        if not wid:
            continue
        entry = by_warehouse.setdefault(wid, {"warehouse_id": wid, "example_postings": []})
        if len(entry["example_postings"]) < 3:
            entry["example_postings"].append(
                {
                    "posting_number": p.get("posting_number"),
                    "delivery_method_name": (p.get("delivery_method") or {}).get("name"),
                }
            )
    return sorted(by_warehouse.values(), key=lambda w: w["warehouse_id"])


def update_stocks(items: List[dict], *, retries: int = 3) -> dict:
    """
    items: [{"offer_id": "...", "stock": 5, "warehouse_id": 123}, ...]
    (product_id тоже подходит вместо offer_id). Обновление остатков —
    быстрый метод, отдельный от редактирования карточки. Максимум 100
    товаров за один запрос.

    ВАЖНО: warehouse_id ОБЯЗАТЕЛЕН в каждом элементе — без него Ozon
    отвечает 400 "WarehouseId: value must be greater than 0" (проверено на
    живом запуске push-stock 10.09.2026, изначально это поле не
    передавалось). Список складов — см. get_warehouses() / main.py
    --ozon-warehouses, нужный id кладётся в OZON_WAREHOUSE_ID.
    """
    # ENDPOINT: POST /v2/products/stocks — подтверждено в живой документации 02.09.2026
    return _post("/v2/products/stocks", {"stocks": items}, retries=retries)


def get_stocks(offer_ids: List[str]) -> List[dict]:
    """
    Текущий остаток по товарам (сколько реально доступно к продаже на
    складах Ozon — FBO+FBS) по offer_id. Используется ОДИН РАЗ (см. main.py
    --pull-ozon-stock), чтобы подтянуть стартовый остаток для товаров, у
    которых в "Кол-во к продаже" ещё пусто (обычный сценарий — товар давно
    продаётся, но остаток никогда не заводили в этой таблице). Дальше
    источником истины по остатку снова становится только сам xlsx +
    sync-orders/push-stock — этот метод не вызывается автоматически.

    ENDPOINT: POST /v4/product/info/stocks (НЕ v2 — v2/product/info/stocks
    реально отдаёт 404 в этом кабинете, проверено на живом запуске
    pull-ozon-stock 10.09.2026; v4 подтверждён по списку методов пакета
    ozon-api-client на PyPI, но полная форма запроса/ответа там не
    приведена — по аналогии с уже проверенным /v4/product/info/attributes
    в этом файле (см. get_product_names) используется тот же формат тела
    запроса "filter + last_id + limit", НО БЕЗ пагинации по last_id — при
    явном фильтре по offer_id (<=1000 за раз) все результаты приходят в
    одном ответе; пагинация здесь однажды привела к зависанию (Ozon не
    обнулял last_id), поэтому убрана. ТОЧНАЯ форма
    ответа (как называется поле с количеством внутри "stocks" — present,
    reserved, type и т.п.) на реальных данных НЕ проверена — при первом
    успешном запуске pull-ozon-stock в логе печатается сырой ответ по
    первым товарам, сверьте его с тем, что реально пришло, и поправьте
    разбор в catalog_editor.stock_from_ozon_item, если имена полей не
    совпали.
    """
    out: List[dict] = []
    chunk = 1000
    for i in range(0, len(offer_ids), chunk):
        batch = offer_ids[i : i + chunk]
        # ОДИН запрос на пачку (не пагинируем через last_id): batch уже
        # ограничен явным списком offer_id (<=1000), так что все совпадения
        # приходят в первом же ответе. ВАЖНО: pull-ozon-stock однажды ушёл
        # в бесконечный цикл здесь — Ozon, похоже, при фильтре по явному
        # списку offer_id не обнуляет last_id, когда результатов больше нет,
        # так что "while not last_id" никогда не завершался. Один запрос на
        # пачку убирает этот риск полностью.
        data = _post(
            "/v4/product/info/stocks",
            {"filter": {"offer_id": batch, "visibility": "ALL"}, "last_id": "", "limit": min(len(batch), 1000)},
        )
        items = data.get("items")
        if items is None:
            items = data.get("result", {}).get("items", [])
        out.extend(items)
    return out


def get_product_info_list(offer_ids: List[str]) -> List[dict]:
    """
    Подробная информация по товарам батчем, включая статус создания/
    модерации и ошибки — используется для диагностики, когда push-stock
    падает с PRODUCT_IS_NOT_CREATED, чтобы понять реальную причину
    (ещё обрабатывается, не прошёл модерацию, ошибки валидации и т.п.).

    ИСТОРИЯ: сначала пробовали /v2/product/info и /v1/product/info по
    одному товару за раз — ОБА вернули живьём 404 "page not found"
    10.09.2026 (пути в принципе не существуют в этом кабинете, не просто
    "obsolete"). В комментарии к get_product_names() выше уже отмечено,
    что /v3/product/info/list живьём проверялся 02.09.2026 и содержит
    именно ошибки модерации (просто не содержит названия) — переходим на
    него; на случай, если и этот путь окажется неверным, добавлен откат
    на /v2/product/info/list.
    """
    out: List[dict] = []
    chunk = 1000
    last_error: Optional[Exception] = None
    for i in range(0, len(offer_ids), chunk):
        batch = offer_ids[i : i + chunk]
        data = None
        for path in ("/v3/product/info/list", "/v2/product/info/list"):
            try:
                data = _post(path, {"offer_id": batch, "product_id": [], "sku": []})
                break
            except OzonApiError as exc:
                last_error = exc
                continue
        if data is None:
            out.append({"_error": str(last_error), "_offer_ids": batch})
            continue
        items = data.get("items")
        if items is None:
            items = data.get("result", {}).get("items", [])
        out.extend(items)
    return out


def resolve_product_ids(offer_ids: List[str]) -> Dict[str, int]:
    """
    offer_id -> внутренний числовой product_id Ozon — нужен для
    archive_products/unarchive_products (эти методы принимают именно
    product_id, а не offer_id, в отличие от большинства остального API).
    Использует тот же /v3/product/info/list, что и get_product_info_list —
    берём product_id (или id, на случай другого имени поля в ответе) из
    каждого найденного товара; offer_id, для которых ничего не нашлось,
    просто отсутствуют в результате (вызывающий код должен это проверить).
    """
    items = get_product_info_list(offer_ids)
    out: Dict[str, int] = {}
    for it in items:
        if not isinstance(it, dict) or it.get("_error"):
            continue
        offer_id = it.get("offer_id")
        pid = it.get("product_id") or it.get("id")
        if offer_id and pid:
            out[str(offer_id)] = int(pid)
    return out


def archive_products(product_ids: List[int]) -> dict:
    """
    Переводит товары в архив на Ozon — ОБРАТИМО (см. unarchive_products),
    в отличие от удаления. Архивные товары пропадают с витрины и из
    активного каталога продавца, но остаются в системе со всей историей
    (заказы, отзывы и т.п.) и в любой момент восстанавливаются обратно.
    Решение пользователя 2026-09-16: нужен именно архив, а не удаление —
    "мне бы в архив чтобы если мы чтото важное удалили я могу потом
    проверить".
    """
    # ENDPOINT: POST /v1/product/archive
    return _post("/v1/product/archive", {"product_id": product_ids})


def unarchive_products(product_ids: List[int]) -> dict:
    """Возвращает товары из архива обратно в активный каталог (см. archive_products)."""
    # ENDPOINT: POST /v1/product/unarchive
    return _post("/v1/product/unarchive", {"product_id": product_ids})


def update_prices(items: List[dict]) -> dict:
    """
    items: [{"offer_id": "...", "price": "1500", "old_price": "0",
             "currency_code": "RUB"}, ...]
    Обновление цен — тоже быстрый метод, отдельный от карточки.
    """
    # ENDPOINT: POST /v1/product/import/prices
    from ozon_profit_guard import reject_legacy_write
    reject_legacy_write(items)
    return _post("/v1/product/import/prices", {"prices": items})


def _get(path: str) -> dict:
    url = f"{config.ozon_api_base}{path}"
    resp = requests.get(url, headers=_headers(), timeout=config.request_timeout_seconds)
    if not resp.ok:
        raise OzonApiError(f"Ozon {path} вернул {resp.status_code}: {resp.text[:500]}")
    try:
        return resp.json()
    except ValueError:
        return {}


def get_actions() -> List[dict]:
    """Акции, доступные продавцу (id, title, action_type, ...)."""
    # ENDPOINT: GET /v1/actions  (если 404 — сверить путь в docs.ozon.ru/api/seller, раздел «Акции»)
    data = _get("/v1/actions")
    return data.get("result") or []


def get_action_products(action_id: int) -> List[dict]:
    """Товары, участвующие в акции (id = product_id)."""
    out: List[dict] = []
    offset = 0
    while True:
        # ENDPOINT: POST /v1/actions/products
        data = _post("/v1/actions/products", {"action_id": action_id, "limit": 100, "offset": offset})
        res = data.get("result") or {}
        rows = res.get("products") or []
        out.extend(rows)
        offset += len(rows)
        if not rows or offset >= int(res.get("total") or 0):
            break
    return out


def deactivate_action_products(action_id: int, product_ids: List[int]) -> dict:
    """
    Убрать товары из акции. С 19.10.2026 (единая предельная цена) Ozon закрыл
    /v1/actions/products/deactivate («blocked due to unified price logic») — основной путь
    теперь /v2/actions/products/deactivate (проверено пробой diag-ozon-promos 27.10.2026).
    v1 оставлен запасным на случай, если v2 у аккаунта ещё не включён (404).
    Ответ нормализуем к старому виду: {"result": {"product_ids": [...], "rejected": [...]}}.
    """
    payload = {"action_id": action_id, "product_ids": product_ids}
    try:
        resp = _post("/v2/actions/products/deactivate", payload)
    except OzonApiError as exc:
        if " 404" not in str(exc):
            raise
        return _post("/v1/actions/products/deactivate", payload)
    res = resp.get("result") if isinstance(resp.get("result"), dict) else resp
    return {"result": {"product_ids": res.get("product_ids") or [], "rejected": res.get("rejected") or []},
            "raw": resp}


def get_category_tree(language: str = "RU") -> List[dict]:
    """Current Ozon category/type tree (description_category_id + type_id).

    /v2/category/tree was retired by Ozon in June 2024. It now returns 404
    and must never be used to guess a category for diagnostic tools.
    """
    data = _post("/v1/description-category/tree", {"language": language})
    result = data.get("result", [])
    if not isinstance(result, list):
        raise OzonApiError("Ozon category tree response has no category list")
    return result


_category_attribute_working_path: Optional[str] = None

# У Ozon этот метод несколько раз переезжал вместе с переходом на
# description_category_id (старый /v2/category/attribute у части кабинетов
# уже отдаёт 404). Пробуем по очереди — какой сработает, тот и запоминаем
# на остаток запуска, чтобы не дёргать зря остальные при каждом вызове.
_CATEGORY_ATTRIBUTE_CANDIDATES = [
    "/v1/description-category/attribute",
    "/v4/category/attribute",
    "/v3/category/attribute",
    "/v2/category/attribute",
]


def get_category_attributes(description_category_id: int, type_id: int, language: str = "RU") -> List[dict]:
    """
    Обязательные и необязательные характеристики для конкретной категории/типа
    товара. НЕ ДО КОНЦА ПРОВЕРЕНО в живой документации (в отличие от
    остальных методов этого файла) — пути ниже перебираются по очереди,
    первый успешный запоминается. Если ни один не сработал — возвращает
    пустой список (используется только для поиска доп. атрибутов вроде
    видео/ТН ВЭД, отсутствие которых не мешает создать сам товар).
    """
    global _category_attribute_working_path

    payload = {
        "description_category_id": description_category_id,
        "type_id": type_id,
        "language": language,
    }

    candidates = (
        [_category_attribute_working_path] + _CATEGORY_ATTRIBUTE_CANDIDATES
        if _category_attribute_working_path
        else _CATEGORY_ATTRIBUTE_CANDIDATES
    )

    last_error: Optional[Exception] = None
    for path in candidates:
        try:
            data = _post(path, payload)
            _category_attribute_working_path = path
            return data.get("result", [])
        except OzonApiError as exc:
            last_error = exc
            continue

    logger.warning(
        "Не удалось получить характеристики категории %s/%s ни по одному из известных "
        "путей (%s): %s",
        description_category_id,
        type_id,
        ", ".join(_CATEGORY_ATTRIBUTE_CANDIDATES),
        last_error,
    )
    return []


def search_attribute_values(description_category_id: int, type_id: int, attribute_id: int,
                            value: str, limit: int = 50) -> List[dict]:
    """
    Поиск значений справочника характеристики по тексту (например, код ТН ВЭД).
    Возвращает список {"id": ..., "value": ..., "info": ...}. Только чтение.
    """
    # ENDPOINT: POST /v1/description-category/attribute/values/search
    data = _post(
        "/v1/description-category/attribute/values/search",
        {
            "attribute_id": attribute_id,
            "description_category_id": description_category_id,
            "type_id": type_id,
            "value": value,
            "limit": limit,
        },
    )
    return data.get("result", []) or []


def import_products(items: List[dict], *, retries: int = 3) -> dict:
    """
    Создание/обновление карточек товара. Структура каждого элемента items
    зависит от категории (обязательные attributes) — см. get_category_attributes.
    Метод асинхронный — возвращает task_id, статус проверяется отдельным вызовом.
    """
    # ENDPOINT: POST /v3/product/import
    return _post("/v3/product/import", {"items": items}, retries=retries)


def update_attributes(items: List[dict]) -> dict:
    """
    Точечно меняет ТОЛЬКО перечисленные характеристики карточек (остальное — название,
    фото, цена, остатки — не затрагивается).
    items: [{"offer_id": "...", "attributes": [{"id": 7236, "complex_id": 0, "values": [{"value": "..."}]}]}]
    """
    # ENDPOINT: POST /v1/product/attributes/update
    return _post("/v1/product/attributes/update", {"items": items})


def get_import_status(task_id: int) -> dict:
    # ENDPOINT: POST /v1/product/import/info — исправлено 02.09.2026:
    # живая документация docs.ozon.ru показывает v1, а не v3 (была ошибка).
    return _post("/v1/product/import/info", {"task_id": task_id})


def _list_postings(path: str, since_iso: str, to_iso: str, with_fields: dict, retries: int = 3) -> List[dict]:
    """
    Общий постраничный обход списка отправлений Ozon (новые методы с 10.2026):
    страница не больше 100 (limit 101 → 400), пагинация курсором
    (ответ {postings, has_next, cursor}, иногда в обёртке result). Если курсора
    нет, а has_next=true — запасной путь через offset. Защита от зацикливания:
    курсор, который уже был, останавливает обход.
    """
    out: List[dict] = []
    cursor = ""
    offset = 0
    seen = set()
    for _ in range(500):
        body = {"filter": {"since": since_iso, "to": to_iso}, "limit": 100, "with": with_fields}
        if cursor:
            body["cursor"] = cursor
        elif offset:
            body["offset"] = offset
        data = _post(path, body, retries=retries)
        res = data.get("result", data) if isinstance(data, dict) else data
        if isinstance(res, list):
            postings, has_next, nxt = res, len(res) >= 100, ""
        else:
            postings = res.get("postings") or []
            has_next = bool(res.get("has_next"))
            nxt = res.get("cursor") or ""
        out.extend(postings)
        if not has_next or not postings:
            break
        if nxt:
            if nxt in seen:
                break
            seen.add(nxt)
            cursor = nxt
        else:
            offset += len(postings)
    return out


def get_fbs_orders_since(since_iso: str, to_iso: str) -> List[dict]:
    """
    Заказы FBS (продавец сам хранит и отгружает товар) за период —
    используется для автоматического списания остатков при продаже (см.
    stock_sync.py). Каждый posting содержит "products": [{"offer_id",
    "quantity", ...}] — offer_id совпадает с артикулом в каталоге.
    """
    # ENDPOINT: POST /v4/posting/fbs/list — /v3 Ozon отключил (404, ~19.10.2026);
    # страницы по 100, курсор. retries=6: метод часто упирается в лимит запросов.
    return _list_postings(
        "/v4/posting/fbs/list", since_iso, to_iso,
        {"analytics_data": False, "financial_data": False}, retries=6,
    )


def get_fbo_orders_since(since_iso: str, to_iso: str) -> List[dict]:
    """
    Заказы FBO (товар на складе Ozon) за период — тот же смысл и формат
    products[].offer_id/quantity, что у FBS.
    """
    # ENDPOINT: POST /v3/posting/fbo/list (v2 отключён 20.10.2026); limit ≤ 100 —
    # с 1000 Ozon отвечает 400 "value must be inside range (0, 100]".
    return _list_postings(
        "/v3/posting/fbo/list", since_iso, to_iso,
        {"analytics_data": False, "financial_data": False, "legal_info": False},
    )


def test_connection() -> bool:
    """Лёгкая проверка, что Client-Id/Api-Key верные и Ozon отвечает."""
    try:
        _post("/v3/product/list", {"filter": {}, "last_id": "", "limit": 1})
        return True
    except OzonApiError as exc:
        logger.error("Ozon: проверка соединения не удалась: %s", exc)
        return False


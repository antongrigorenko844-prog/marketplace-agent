"""Read-only visual index from LEOPARTS's EXISTING Avito product photographs.
No AI-generated or redrawn product parts. No seller/API writes.
"""
from pathlib import Path
from shutil import copy2
from PIL import Image, ImageDraw, ImageFont, ImageOps
import json

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"data/avito_reinforced_kit_sources_20261208"
OUT.mkdir(exist_ok=True)
ROOT_PHOTOS=ROOT/"photos_avito"
GROUPS=[
 ("PLATE","0am325066ae",["0am325066ae_1.jpg","0am325066ae_2.jpg"]),
 ("GASKET KIT","0am325025m",["0am325025m_1.jpg","0am325025m_2.jpg","0am325025m_3.jpg"]),
 ("COVER GASKET","0AM325443D",["0AM325443D_1.jpg","0AM325443D_2.jpg"]),
 ("2 ORIGINAL BOOTS","plita-filtr-pylniki-orig",["plita-filtr-pylniki-orig_1.jpg","plita-filtr-pylniki-orig_2.jpg"]),
 ("BOOT ALT","123014‑AF",["123014‑AF_1.jpg"]),
 ("SEPARATOR VAG","0AM325467J",["0AM325467J_1.jpg"]),
 ("SEPARATOR PHOTO ALT","separatornaya-plastina-dq200",["separatornaya-plastina-dq200_1.png"]),
 ("SEP + SOLENOID","0am325025j",["0am325025j_1.jpg","0am325025j_2.jpg"]),
 ("SOLENOID PLATES VAG","plastiny-solenoid-orig",["plastiny-solenoid-orig_1.jpg","plastiny-solenoid-orig_2.jpg"]),
 ("2 REINFORCED PISTONS","porshni-usil-pylniki-kryshki-v2",["porshni-usil-pylniki-kryshki-v2_1.jpg","porshni-usil-pylniki-kryshki-v2_2.jpg"]),
 ("REINFORCED PISTON","0am325066AC",["0am325066AC_1.jpg"]),
 ("GASKETS ALT","0cw0am325025",["0cw0am325025_1.jpg"]),
 ("KITS ALT","0am325025hfe",["0am325025hfe_1.jpg"]),
]
def font(size,bold=False):
    name="/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    return ImageFont.truetype(name,size)
tiles=[]
manifest=[]
for label,folder,names in GROUPS:
    for name in names:
        path=ROOT_PHOTOS/folder/name
        if not path.is_file(): raise FileNotFoundError(path)
        source_copy=OUT/"assets"/folder/name
        source_copy.parent.mkdir(parents=True,exist_ok=True)
        copy2(path,source_copy)
        with Image.open(path) as image:
            rgb=ImageOps.exif_transpose(image).convert("RGB")
            tiles.append((label,name,rgb.copy()))
            manifest.append({"part":label,"path":str(path.relative_to(ROOT)), "original_size":list(rgb.size)})
W,H=1300,440
cols=4; rows=(len(tiles)+cols-1)//cols
canvas=Image.new("RGB",(cols*W,rows*H),(20,23,28))
d=ImageDraw.Draw(canvas)
for ix,(label,name,original) in enumerate(tiles):
    x,y=(ix%cols)*W,(ix//cols)*H
    d.rounded_rectangle((x+12,y+12,x+W-12,y+H-12),radius=20,fill=(240,241,240),outline=(235,96,11),width=7)
    thumb=ImageOps.contain(original,(W-60,H-125),Image.Resampling.LANCZOS)
    canvas.paste(thumb,(x+(W-thumb.width)//2,y+28+(H-125-thumb.height)//2))
    d.rounded_rectangle((x+24,y+H-104,x+W-24,y+H-24),radius=12,fill=(24,27,31))
    d.text((x+36,y+H-96),label,fill=(255,130,19),font=font(24,True))
    d.text((x+36,y+H-62),name,fill=(255,255,255),font=font(20))
canvas.save(OUT/"contact_sheet.jpg",quality=87,optimize=True)
(OUT/"sources.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
print("SHEET_READY",len(manifest),"parts_photographed_source",sorted({r["part"] for r in manifest}))

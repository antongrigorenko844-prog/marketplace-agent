"""Publish the four owner-approved LEOPARTS photo-only DQ200 trade-in cards.
Source photos: existing original product photos in the repository.
Only the first <picture> element for four SKU offers is changed. Never edit pricing, stock, names or ads.
"""
from __future__ import annotations
import argparse, copy, hashlib, re
from pathlib import Path
import xml.etree.ElementTree as ET
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageOps
import numpy as np
import cv2

REPO = Path(__file__).resolve().parents[1]
OUT_REL = Path('assets/direct-dq200-20261201')
FEED = Path('feeds/dq200_candidate.yml')
PREFIX = 'https://raw.githubusercontent.com/antongrigorenko844-prog/marketplace-agent/main/'
BOLD = '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'
NAVY=(12,26,46); ORANGE=(245,112,21); WHITE=(255,255,255)
SPECS=[('0am325025hx','0AM325025HX',4,'С ПЛАТОЙ','6 000 ₽'),
       ('0am325025hxf','0AM325025HXF',1,'С ПЛАТОЙ','6 000 ₽'),
       ('0am325025x','0AM325025X',2,'НОВЫЕ СОЛЕНОИДЫ','4 000 ₽'),
       ('0am325025h','0AM325025H',0,'НА СТЕНДЕ','4 000 ₽')]
ROIS={1:(190,280,1120,1045),2:(345,310,1190,1055),4:(165,175,1120,1025)}
SOURCES={1:'photos/0am325025HX/0am325025HX_1.png',
         2:'photos/0am325025H/0am325025H_2.png',
         4:'photos/0am325025HX/0am325025HX_2.png'}
BENCH='assets/product-intake-v2/bridge/avito-dq200-20261126/04_test_bench.jpeg'

def font(n):return ImageFont.truetype(BOLD,n)

def render(repo,out):
    out.mkdir(parents=True,exist_ok=True)
    cutouts={}
    for idx,(x0,y0,x1,y1) in ROIS.items():
        img=Image.open(repo/SOURCES[idx]).convert('RGB')
        ar=np.array(img)[y0:y1,x0:x1].astype(np.int16)
        r,g,b=ar[:,:,0],ar[:,:,1],ar[:,:,2]
        orange=(r>210)&(g>=70)&(g<210)&(b<145)&((r-g)>50)&((g-b)>14)
        alpha=np.where(orange,0,255).astype('uint8')
        yy,xx=np.mgrid[y0:y1,x0:x1]
        if idx==1:
            alpha[(xx<490)&(yy>405)&(yy<850)]=0
            alpha[(xx>=365)&(xx<525)&(yy>=300)&(yy<560)&(~orange)&(r<165)]=255
        elif idx==2:alpha[(xx<490)&(yy>410)&(yy<845)]=0
        elif idx==4:
            alpha[(yy<212)]=0
            mask=Image.new('L',(x1-x0,y1-y0),0)
            d=ImageDraw.Draw(mask)
            poly=[(459,219),(471,213),(495,211),(519,211),(539,217),(546,225),(545,249),(534,264),(477,264),(464,251)]
            d.polygon([(x-x0,y-y0) for x,y in poly],fill=255)
            alpha[np.array(mask)>0]=255
            alpha[(yy<260)&(r>220)&(g>220)&(b>215)]=0
        n,lab,stat,_=cv2.connectedComponentsWithStats(alpha,8)
        keep=np.zeros_like(alpha)
        for j in range(1,n):
            if stat[j,cv2.CC_STAT_AREA]>=400:keep[lab==j]=255
        alpha=cv2.GaussianBlur(keep,(3,3),.65)
        obj=Image.fromarray(np.dstack([ar.astype('uint8'),alpha]),'RGBA')
        bb=obj.getchannel('A').getbbox()
        assert bb,'Empty photo alpha'
        cutouts[idx]=obj.crop((max(0,bb[0]-12),max(0,bb[1]-12),min(obj.width,bb[2]+12),min(obj.height,bb[3]+12)))
    results={}
    for sku,sku_disp,idx,feature,rebate in SPECS:
        bg=Image.new('RGB',(1200,1200));pix=bg.load()
        for y in range(1200):
            v=max(0,min(9,int((y-140)/960*9)))
            for x in range(1200):pix[x,y]=(246-v,248-v,250-v)
        canvas=bg.convert('RGBA');d=ImageDraw.Draw(canvas)
        d.polygon([(1120,176),(1200,176),(1200,650),(1176,600)],fill=(255,167,97,70))
        if idx==0:
            photo=Image.open(repo/BENCH).convert('RGB').crop((0,416,949,1280))
            photo=ImageOps.contain(photo,(1000,832),method=Image.Resampling.LANCZOS)
            left=(1200-photo.width)//2;top=185+(832-photo.height)//2
            d.rounded_rectangle((left-9,top-9,left+photo.width+9,top+photo.height+9),radius=24,fill=WHITE,outline=(221,226,230),width=4)
            canvas.paste(photo,(left,top))
        else:
            obj=cutouts[idx]
            limw=1030 if idx!=2 else 970;limh=740
            f=min(limw/obj.width,limh/obj.height);nw=int(obj.width*f);nh=int(obj.height*f)
            obj=obj.resize((nw,nh),Image.Resampling.LANCZOS)
            shadow=Image.new('RGBA',(1200,1200),(0,0,0,0));sd=ImageDraw.Draw(shadow)
            rx=min(405,nw//2)
            sd.ellipse((600-rx,951,600+rx,1015),fill=(0,0,0,60))
            canvas.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(35)))
            canvas.alpha_composite(obj,((1200-nw)//2,257+(780-nh)//2))
        d=ImageDraw.Draw(canvas)
        d.rectangle((0,0,1200,164),fill=NAVY)
        d.rectangle((0,0,20,164),fill=ORANGE)
        d.rectangle((0,164,1200,174),fill=ORANGE)
        d.text((54,15),'LEOPARTS  АКПП',font=font(28),fill=(255,154,58))
        d.text((53,62),'МЕХАТРОНИК DSG7',font=font(60),fill=WHITE)
        d.rounded_rectangle((923,48,1168,122),radius=30,fill=ORANGE)
        if feature=='НОВЫЕ СОЛЕНОИДЫ':
            d.text((995,58),'НОВЫЕ',font=font(23),fill=WHITE)
            d.text((948,87),'СОЛЕНОИДЫ',font=font(23),fill=WHITE)
        else:
            ft=font(31 if len(feature)<15 else 23)
            bb=d.textbbox((0,0),feature,font=ft)
            d.text((923+(245-(bb[2]-bb[0]))//2,69),feature,font=ft,fill=WHITE)
        d.rounded_rectangle((50,186,351,247),radius=22,fill=WHITE,outline=(224,229,235),width=2)
        d.text((71,199),'DQ200  •  0AM/0CW',font=font(28),fill=NAVY)
        # Trade-in message agreed by owner, without internal SKU printed on the image.
        d.rectangle((0,1040,1199,1199),fill=(12,26,45))
        d.rectangle((0,1039,1199,1050),fill=(255,121,20))
        d.text((50,1066),'СТАРЫЙ МЕХАТРОНИК',font=font(42),fill=WHITE)
        d.text((50,1123),'В ЗАЧЁТ',font=font(48),fill=WHITE)
        d.rounded_rectangle((762,1060,1165,1186),radius=25,fill=(255,121,20))
        bb=d.textbbox((0,0),rebate,font=font(74))
        d.text((762+(403-(bb[2]-bb[0]))/2,1056+(126-(bb[3]-bb[1]))/2-bb[1]),rebate,font=font(74),fill=WHITE)
        p=out/(sku_disp+'_original_photo_tradein.png')
        canvas.convert('RGB').save(p,optimize=True)
        assert Image.open(p).size==(1200,1200)
        results[sku]=(p,hashlib.sha256(p.read_bytes()).hexdigest())
    return results

def patch_feed(repo,photos):
    path=repo/FEED
    orig=path.read_bytes();root=ET.fromstring(orig)
    offers={o.attrib['id']:o for o in root.findall('./shop/offers/offer')}
    assert len(offers)==12,'Unexpected offer count; refusing to change feed'
    assert set(photos).issubset(offers),'Missing expected SKU'
    text=orig.decode('utf-8')
    for sku,(p,digest) in photos.items():
        url=PREFIX+str(OUT_REL/p.name)+'?v='+digest[:16]
        reg=r'(<offer id="'+re.escape(sku)+r'"[^>]*>.*?<picture>)([^<]+)(</picture>)'
        text,count=re.subn(reg,lambda m:m.group(1)+url+m.group(3),text,count=1,flags=re.S)
        assert count==1,'Picture mapping ambiguous for '+sku
    newroot=ET.fromstring(text)
    newoffers={o.attrib['id']:o for o in newroot.findall('./shop/offers/offer')}
    for sku in photos:
        b=offers[sku];a=newoffers[sku]
        assert len(b.findall('picture'))>=1 and len(a.findall('picture'))>=1
        b.findall('picture')[0].text=None;a.findall('picture')[0].text=None
        assert ET.canonicalize(ET.tostring(a,encoding='unicode'))==ET.canonicalize(ET.tostring(b,encoding='unicode')),'Unrelated fields changed for '+sku
    assert len(newoffers)==12
    for sku in set(offers)-set(photos):
        assert ET.tostring(offers[sku])==ET.tostring(newoffers[sku]),'Unrelated SKU changed'
    path.write_text(text,encoding='utf-8')
    return hashlib.sha256(orig).hexdigest(),hashlib.sha256(text.encode('utf-8')).hexdigest()

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--root',type=Path,default=REPO)
    parser.add_argument('--output',type=Path,default=None);parser.add_argument('--apply-feed',action='store_true')
    args=parser.parse_args();r=args.root.resolve();out=args.output or r/OUT_REL
    photos=render(r,out)
    print('IMAGES',[(k,v[0].name,v[0].stat().st_size) for k,v in photos.items()])
    if args.apply_feed:
        before,after=patch_feed(r,photos)
        print('FEED_SHA256',before,after)

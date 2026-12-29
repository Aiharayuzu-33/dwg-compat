"""Streaming exporter for a checked subset of planar EXB records (ezexb 0.3.5)."""
from collections import Counter, defaultdict
import itertools
import json
import math
from math import sin, cos, atan2, degrees
import os
from pathlib import Path
import re
import struct


def require(test, reason="EXB 图元参数超出支持范围"):
    if not test:
        raise ValueError(reason + "，已停止以免漏画或误标。")


def tag(*seq):
    return '\n'.join(map(str, seq)) + '\n'


def pt(a, p):
    require(len(p) < 3 or p[2] == 0, "不支持三维坐标")
    return tag(a, p[0], a+10, p[1], a+20, 0)


def preamble(layers, fonts):
    yield tag(0,'SECTION',2,'HEADER',9,'$ACADVER',1,'AC1027',9,'$HANDSEED',5,'F00000',
              9,'$INSUNITS',70,0,9,'$MEASUREMENT',70,1,0,'ENDSEC',0,'SECTION',2,'TABLES')
    for index, (name, records) in enumerate([
        ('LTYPE', [(k, tag(3,'',72,65,73,0,40,0.0)) for k in ['BYBLOCK','BYLAYER','CONTINUOUS']]),
        ('LAYER', [(n, tag(62,7,6,'CONTINUOUS',290,int(n.lower()!='defpoints'),370,-3,390,0)) for n in sorted(set(layers)|{'0'})]),
        ('STYLE', [(n, tag(40,0,41,1,50,0,71,0,42,2.5,3,f,4,'')) for n,f in fonts.items()]),
        ('BLOCK_RECORD', [('*Model_Space',''),('*Paper_Space','')]),
        ('APPID', [('ACAD','')]), ('VIEW',[]), ('UCS',[]), ('VPORT',[]), ('DIMSTYLE',[('Standard',tag(340,'3000'))])
    ]):
        table = str(index+1)
        cls = ('Linetype','Layer','TextStyle','Block','RegApp','','','','DimStyle')[index]
        yield tag(0,'TABLE',2,name,5,table,330,0,100,'AcDbSymbolTable',70,len(records))
        if name == 'DIMSTYLE':
            yield tag(100,'AcDbDimStyleTable',71,0)
        for i,(key,extra) in enumerate(records):
            handle = format((index+1)*0x1000+i,'X')
            yield tag(0,name,105 if name == 'DIMSTYLE' else 5,handle,330,table,100,'AcDbSymbolTableRecord',100,
                      'AcDb'+cls+'TableRecord',2,key,70,0) + extra
        yield tag(0,'ENDTAB')
    yield tag(0,'ENDSEC',0,'SECTION',2,'BLOCKS')
    for i,space in enumerate(['*Model_Space','*Paper_Space']):
        yield tag(0,'BLOCK',5,50+2*i,330,4000+i,100,'AcDbEntity',
              8,0,100,'AcDbBlockBegin',2,space,70,0,10,0,20,0,30,0,3,space,
              1,'',0,'ENDBLK',5,51+2*i,330,4000+i,100,'AcDbEntity',8,0,100,'AcDbBlockEnd')
    yield tag(0,'ENDSEC',0,'SECTION',2,'ENTITIES')

TAIL = tag(0,'ENDSEC',0,'SECTION',2,'OBJECTS',0,'DICTIONARY',5,'60',330,0,100,
           'AcDbDictionary',281,1,0,'ENDSEC',0,'EOF')

def system_fonts():
    folder = Path(os.environ.get('WINDIR',r'C:\Windows'))/'Fonts'
    cn = next((name for name in ('simfang.ttf','simsun.ttc','msyh.ttc')
               if (folder/name).is_file()), None)
    return cn, (folder/'seguisym.ttf').is_file()


class Writer:
    def __init__(self, doc):
        self.counts = Counter()
        self.info = Counter()
        self.tokens = []
        self.handle = 0x10000
        self.layers = {}
        models = [s['block_id'] for s in doc['space_context']['spaces']
                  if s['name']['value'].lower() == 'model']
        require(len(models)==1, "仅支持单一模型空间")
        self.model = models[0]
        self.stream = next(b['stream_path'] for b in doc['blocks'] if b['definition']['id']==self.model)
        self.styles = {s['id']: s['western_font']['value'].lower()
                       for s in doc['text_style_context']['styles']}
        self.solid = {s['id'] for s in doc['styles']['linetypes']
                      if s['name']['value'].lower() in ('实线','continuous','solid')}
        for layer in doc['styles']['layers']:
            if layer['on'] and not layer['frozen']:
                name = layer['name']['value']
                require(0 < len(name) <= 200 and not re.search(r'[\x00-\x1f<>/\\":;?*|=,]',name), "不支持此图层名")
                self.layers[layer['id']] = name
        require(len(self.layers)<4095 and len({n.casefold() for n in self.layers.values()})==len(self.layers))
        cn, symbols = system_fonts()
        require(cn, "转换 EXB 需要中文字体。请先在 Windows 中安装仿宋、宋体或微软雅黑")
        self.fonts = {'Standard':cn,'EXB_CN':cn}
        if symbols:
            self.fonts['EXB_SYMBOL']='seguisym.ttf'

    def obj(self,t,typ,lay,lw):
        self.handle += 1
        self.counts[t] += 1
        return tag(0,t,5,format(self.handle,'X'),330,'4000',100,'AcDbEntity',8,lay,370,lw,100,typ)

    def polypts(self,g):
        require(g['kind']=='Polyline' and all(not (q['bulge'] or q['start_width'] or q['end_width']) for q in g['vertices']))
        return [z['point'] for z in g['vertices']]
    def geometry(self, g, layer, lw):
        k = g['kind']
        def spec(t,typ):
            return self.obj(t, typ, layer, lw)
        if k=='Line':
            return spec('LINE','AcDbLine')+pt(10,g['start'])+pt(11,g['end'])
        if k=='Polyline':
            v=self.polypts(g)
            require(len(v)>=2)
            return spec('LWPOLYLINE','AcDbPolyline')+tag(90,len(v),70,int(g['closed']))+''.join(tag(10,p[0],20,p[1]) for p in v)
        if k in ['Arc','Circle']:
            x,y,z=g['center'];r=g['radius']
            require(not z and r>0)
            body=spec(k.upper(),'AcDbCircle')+pt(10,g['center'])+tag(40,r)
            if k=='Arc':
                angle=lambda p:atan2(p[1]-y,p[0]-x)
                st=angle(g['start']);end=angle(g['end'])
                require(abs((end-st)%(2*math.pi)-g['sweep_angle'])<1e-6)
                body+=tag(100,'AcDbArc',50,degrees(st)%360,51,degrees(end)%360)
            return body
        if k=='Ellipse':
            a,b,t=g['major_radius'],g['minor_radius'],g['rotation']
            require(a>=b>0 and abs(g['end_angle']-g['start_angle']-2*math.pi)<1e-6)
            return spec('ELLIPSE','AcDbEllipse')+pt(10,g['center'])+pt(11,(a*cos(t),a*sin(t)))+tag(40,b/a,41,0,42,2*math.pi)
        if k=='Nurbs':
            v=g['control_points'];kn=g['knots'];deg=g['degree']
            require(all(p[3]==1 and p[2]==0 for p in v) and len(kn)==len(v)+deg+1)
            return spec('SPLINE','AcDbSpline')+tag(210,0,220,0,230,1,70,8,71,deg,72,len(kn),73,len(v),74,0)+''.join(tag(40,x) for x in kn)+''.join(pt(10,p) for p in v)
        if k=='Solid':
            loops=g['boundary']['loops']
            ps=[]
            for loop in loops:
                curves=[c['geometry'] for c in loop['curves']]
                if len(curves)==1:
                    pts=self.polypts(curves[0])
                else:
                    require(all(c['kind']=='Line' and c['start']==curves[i-1]['end']
                                for i,c in enumerate(curves)), "不支持此填充边界")
                    pts=[c['start'][:2] for c in curves]
                vs=[]
                for p in pts:
                    if not vs or p!=vs[-1]:vs.append(p)
                if vs[0]==vs[-1]:vs.pop()
                require(len(vs)>=3)
                ps.append(vs)
            return spec('HATCH','AcDbHatch')+pt(10,(0,0))+tag(210,0,220,0,230,1,2,'SOLID',70,1,71,0,91,len(ps))+''.join(tag(92,3 if j==0 else 2,72,0,73,1,93,len(vs))+''.join(tag(10,x,20,y) for x,y in vs)+tag(97,0) for j,vs in enumerate(ps))+tag(75,0,76,1,98,0)
        raise ValueError(f"EXB 暂不支持 {k}，已停止以免丢图。")

    def label(self, s, pos, h, ah, aw, t, style, layer, align=0):
        if not s:
            self.info['empty'] += 1
            return ''
        require(align in (0,4) and h>0 and ah>0 and aw>0 and not pos[2], "文字定位不受支持")
        s = re.sub(r'^\\A3;', '', s)
        oblique = 0
        italic = re.fullmatch(r'\{\\Q(-?\d+);([^{}\\]+)\}', s)
        if italic:
            oblique, s = int(italic[1]), italic[2]
        require(0<len(s.encode('utf8'))<=255 and not re.search(r'[\x00-\x1f\\]',s), "暂不支持此段文字格式")
        height = min(.76*h,.93*ah)
        x,y = pos[:2]
        def rotate(dx,dy):
            return x+dx*cos(t)-dy*sin(t), y+dx*sin(t)+dy*cos(t)
        left, bottom = (-aw/2,-height/2) if align==4 else (0,(ah-height)*.5)
        start = rotate(left,bottom)
        end = rotate(left+aw,bottom)
        face=self.styles.get(style,'')
        require("gdt" not in face or face=='amgdt', "未知公差字库")
        if face=='amgdt':
            require(s=='x', '未验证的 AMGDT 编码 '+s[:8])
            self.info['depth'] += 1
            def point(u,v):
                return rotate(left+aw*u,bottom+height*v)
            top, tip = point(.5,1), point(.5,0)
            return ''.join(self.obj('LINE','AcDbLine',layer,18)+pt(10,a)+pt(11,b)
                           for a,b in [(point(.08,1),point(.92,1)),(top,tip),
                                       (point(.24,.55),tip),(tip,point(.76,.55))])
        # A single letter can also be a drawing revision. Only flag a
        # horizontal sequence that looks like a tolerance followed by a datum.
        token = s.strip()
        if abs(t) < 1e-6 and re.fullmatch(r"d|[A-Z]|[0-9]+(?:[.,][0-9]+)?", token):
            self.tokens.append((layer,x,y,token,h))
        font = 'EXB_CN'
        if any(c in 'Øø∅⌀⌖⌵↧⌴' for c in s):
            require('EXB_SYMBOL' in self.fonts, '缺少 Segoe UI Symbol 字体')
            if all(ord(c)<128 or c in 'Øø∅⌀⌖⌵↧⌴±°' for c in s):
                font = 'EXB_SYMBOL'
                self.info['symbols'] += 1
            else:
                self.info['mixed'] += 1
        def fitted(text, p1, p2):
            return (self.obj('TEXT','AcDbText',layer,18)+pt(10,p1)
                    +tag(40,height,1,text,50,degrees(t),51,oblique,7,font,72,5)
                    +pt(11,p2)+tag(100,'AcDbText',73,0))

        # Avoid an unterminated CAD escape at the end of literal PDF text.
        # Never split %%c, %%p, %%d, %%% or other control sequences.
        if s.count('%') == 2 and s.rstrip().endswith('%%'):
            self.info['percent_pairs'] += 1
            split = s.index('%') + 1
            units = sum(2 if ord(ch)>255 else 1 for ch in s.rstrip())
            mid = rotate(left+aw*(units-1)/units, bottom)
            return fitted(s[:split],start,mid) + fitted(s[split:],mid,end)
        return fitted(s,start,end)

    def review_positions(self):
        rows = defaultdict(list)
        for layer,x,y,text,h in self.tokens:
            rows[layer,math.floor(y)].append((x,y,text,h))
        review = []
        for layer,x,y,text,h in self.tokens:
            if text != 'd':
                continue
            tol = min(1., h*.15)
            following = sorted((a,t) for key in range(math.floor(y-tol),math.floor(y+tol)+1)
                               for a,b,t,_ in rows.get((layer,key),())
                               if x < a < x+8*h and abs(y-b)<=tol)
            if (len(following)>=2 and following[0][1][0].isdigit()
                    and re.fullmatch('[A-Z]',following[1][1])):
                review.append([round(x,2), round(y,2)])
        return review

    def override(self,d,b):
        # Only this bounded, single-run TEXT layout has been verified.
        require(d['stream_path']==self.stream and 'TEXT format override' in d['message'], "不支持此 EXB 记录")
        o,nbytes=d['span']['offset'],d['span']['length']
        r=b[o:o+nbytes]
        require(len(r)==nbytes and r[:16].hex()=='2162d77658435d46bc534449b3004657')
        off=67 if r[25]==0 else 91
        n=struct.unpack_from('<I',r,off)[0]
        require(off+n+191==nbytes and n%2==0 and n>=2 and r[off+2+n:off+4+n]==b'\0\0')
        s=r[off+4:off+2+n].decode('utf-16-le')
        a=r[off+4+n:]
        h,ah,aw,t=struct.unpack_from('<dddd',a)
        scale,status,style,x,y,z=struct.unpack_from('<dii3d',a,37)
        layer=struct.unpack_from('<i',r,off-33)[0]
        require(layer in self.layers and style in self.styles and a[32:37]==bytes.fromhex('3006000000')
                and scale==1 and z==0 and not r[off-9], "文字属性未验证")
        return self.label(s,(x,y,z),h,ah,aw,t,style,self.layers[layer])

    def emit(self,g,layer,lw):
        if g['kind']=='Text':
            require(g['drawing_scale']==1 and not g['writing_direction'] and not g['column_count'])
            return self.label(g['contents'],g['insertion'],g['text_height_stored'],
                              g['area_height_stored'],g['area_width_stored'],g['rotation'],
                              g['style_id_raw'],layer,g['alignment_raw'])
        if g['kind']=='Dimension':
            records=g['presentation_records']
            require(records,"缺少尺寸显示图元")
            self.info['dimension']+=1
            result=[]
            for r in records:
                obj=r['geometry']
                require(obj and not r['unsupported_reason'], "不支持此尺寸的显示图元")
                part=obj['geometry']
                if obj['category']=='Solid':
                    part=dict(part,kind='Solid')
                require(part['kind']!='Dimension')
                result.append(self.emit(part,layer,18))
            return ''.join(result)
        return self.geometry(g,layer,lw)

    def entity(self,e):
        style=e['style']
        require(e['block_id']==self.model,"存在其他布局或块内图元")
        require(not e['attributes']['hide_flag_raw'] and style['layer_id'] in self.layers, "存在隐藏图元或关闭的图层")
        require(style['linetype']['value'] in self.solid|{None}, "存在尚未支持的非实线线型")
        lw=round(100*(style['line_width']['value'] or .18))
        require(0<=lw<=211)
        return self.emit(e['geometry'],self.layers[style['layer_id']],lw)


def export(source, target, progress):
    try:
        from ezexb import raw, ParseOptions
    except ImportError as exc:
        raise RuntimeError("无法加载 EXB 组件。请重新完整解压发行包。使用源码时请安装 ezexb==0.3.5。") from exc
    opts=ParseOptions(max_decoded_stream_bytes=128<<20,max_records=4800000)
    with raw.open(source,options=opts) as c, target.open('w',encoding='utf8',newline='\n',buffering=1048576) as f:
        h,parts=c._native.document_json_chunks(False,2048)
        doc=json.loads(h)
        report=doc['report']
        writer=Writer(doc)
        overrides=[]
        for d in report['diagnostics']:
            if d['code']=='unsupported_entity' and 'TEXT format override' in d['message']:
                overrides.append(d)
            elif d['code'] not in ('unverified_product_build','unsupported_dimension_semantics'):
                raise ValueError("无法完整读取 EXB，已停止。"+d['message'][:130])
        require(len(overrides)==report['unsupported_entity_count'], "有未识别的记录")
        f.writelines(preamble(writer.layers.values(),writer.fonts))
        total=0
        for i,chunk in enumerate(parts):
            if i%25==0:
                progress(f"正在读取 EXB  ·  {total:,} / {report['decoded_entity_count']:,}")
            for e in json.loads(chunk):
                f.write(writer.entity(e))
                total+=1
        if overrides:
            b=c.stream_payload(writer.stream).data
            for d in overrides:
                f.write(writer.override(d,b))
        require(total+len(overrides)+len(doc['blocks'])==report['top_level_record_count'],
                "EXB 有未核对的顶层记录")
        require(total==report['decoded_entity_count'] and writer.counts, "图元数量不符或图纸为空")
        f.write(TAIL)
        return dict(counts=dict(writer.counts),info=dict(writer.info),review=writer.review_positions(),
                    records=total+len(overrides),font=writer.fonts['Standard'])


def objs(name):
    with name.open('r',encoding='utf8') as f:
        it=iter(f)
        for a,b in zip(it,it):
            if b.strip()=='ENTITIES' and a.strip()=='2':break
        cur=None
        for a,b in zip(it,it):
            k=int(a);v=b.rstrip('\n')
            if not k:
                if cur:yield cur
                if v=='ENDSEC':return
                cur=defaultdict(list)
            cur[k].append(v)
        raise ValueError('DXF 回读不完整。')


def compare(original, reopened, expected):
    counts=Counter()
    keys={'LINE':[10,20,30,11,21,31], 'CIRCLE':[10,20,30,40],
          'ELLIPSE':[10,20,11,21,40,41,42], 'LWPOLYLINE':[10,20,70,90],
          'ARC':[10,20,30,40,50,51], 'TEXT':[10,20,11,21,40,50,51,72],
          'HATCH':[10,20,91,93], 'SPLINE':[10,20,30,40,71,72,73]}
    for a,b in itertools.zip_longest(objs(original),objs(reopened)):
        require(a and b,'重开后图元数量不一致')
        t=a[0][0]
        counts[t]+=1
        for k in (0,5,8,7,1):
            require(a.get(k)==b.get(k),f"回读不一致 {t} {a[5]} 组码 {k}")
        for k in keys[t]+[370]:
            p,q=a.get(k,['0']),b.get(k,['0'])
            require(len(p)==len(q),'回读后顶点数量不一致')
            for x,y in zip(p,q):
                u=float(x)-float(y)
                if k in (50,51):
                    u=math.remainder(u,360)
                if not abs(u)<=1e-6:
                    raise ValueError(f"回读不一致 {t} {a[5]} 组码 {k}。")
    require(counts==expected,"回读数量与写入记录不一致")

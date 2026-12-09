"""Bambu Studio plate queue. Each plate is sliced in one engine invocation."""
import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import core

BASE='https://github.com/gantry3d/slicer-engine-wasm/releases/download/v0.2.0/'
CACHE=core.HISTORY.parent/'bambu-2.8.2.61'
PINS={'bambu-engine-core.mjs': 'fd2083e4f2399aa0b6db7ddaf85d718c4145000b817c73bcca80f13c891da440', 'engine-st.mjs': '79181bedbeb3d758bf2a7fb1fa34cde7741aa5efd6eb321f8ec02c842bd42baa', 'engine-st.wasm': '323d1df0cd29cd824668b86e451d661602ecf1d6119922e089288f274b08f014', 'profiles.tar': 'b40423ab040863fd7dbe59994cffa147e3e00e468e0431f35e59da7a9c5d31ae'}
APP='com.bambulab.BambuStudio'
MAX=95*1024**2


class SliceMemoryError(RuntimeError):
    def __init__(self,source,plate,tag,cause):
        self.source=source
        self.plate=plate
        super().__init__(f'{tag} · Движку не удалось выделить память.\n'
            'На обоих устройствах движок PallasCluster ограничен примерно 4 ГиБ на стол. '
            f'Откройте {source} в настольной Bambu Studio, проверьте настройки и заново нарежьте стол {plate}.\n'
            f'Сообщение движка — {cause}')


def check(stop):
    if stop.is_set():
        raise InterruptedError('Нарезка остановлена')

def prepare(stop,update):
    CACHE.mkdir(parents=True,exist_ok=True)
    for name,pin in PINS.items():
        check(stop)
        path=CACHE/name
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest()==pin:
            continue
        update('Первая настройка · загрузка '+name)
        with urllib.request.urlopen(BASE+name,timeout=60) as response:
            data=response.read(16000001)
        if hashlib.sha256(data).hexdigest()!=pin:
            raise ValueError('Неверная контрольная сумма '+name)
        with tempfile.NamedTemporaryFile(dir=CACHE,delete=False) as tmp:
            tmp.write(data)
        os.replace(tmp.name,path)

def local(src,plate,dest,stop,update):
    args=['nice','-n','8','node',str(core.ROOT/'slice-local.mjs'),str(CACHE),str(src),str(plate),str(dest)]
    with tempfile.TemporaryFile() as logs:
        proc=subprocess.Popen(args,stdout=logs,stderr=subprocess.STDOUT)
        offset=0
        try:
            while proc.poll() is None:
                check(stop)
                data=os.pread(logs.fileno(),65536,offset)
                offset+=len(data)
                if data.strip():
                    update(data.decode(errors='replace').strip().splitlines()[-1][:160])
                stop.wait(.15)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
        if proc.returncode:
            logs.seek(max(0,logs.tell()-2000))
            raise RuntimeError(logs.read().decode(errors='replace') or 'Ошибка локального движка')
    info=Path(str(dest)+'.json')
    result=json.loads(info.read_text())
    info.unlink()
    return result

def mobile(src,plate,dest,stop,update):
    with core.channel() as (s,_,_),s.makefile('rb',buffering=131072) as stream:
        s.settimeout(45)
        def line():
            row=stream.readline(131073)
            if not row.endswith(b'\n') or len(row)>131072:
                raise IOError('Нет ответа по USB. Проверьте подключение и Node версии 0.4.')
            if row.startswith(b'FAIL '):
                raise RuntimeError(base64.b64decode(row[5:]).decode())
            return row.rstrip(b'\r\n')
        def send(path):
            with path.open('rb') as f:
                s.sendall(str(path.stat().st_size).encode()+b'\n')
                while data:=f.read(32768):
                    check(stop)
                    s.sendall(base64.b64encode(data)+b'\n')
        s.sendall(b'SLICE1\n')
        reply=line()
        if reply==b'ENGINE':
            update('Первая установка движка на телефон')
            for name in PINS:send(CACHE/name)
        elif reply!=b'READY':
            raise RuntimeError('Обновите Node до версии 0.4')
        update('Передача проекта по USB')
        s.sendall(b'2\n'+base64.b64encode(str(plate).encode())+b'\n')
        send(src)
        s.sendall(base64.b64encode(str(src.stat().st_size).encode())+b'\n0\n')
        digest=hashlib.sha256()
        expected=None
        with dest.open('wb') as out:
            while True:
                if stop.is_set():
                    try:
                        s.sendall(b'CANCEL\n')
                        s.settimeout(2)
                        until=time.monotonic()+3
                        while time.monotonic()<until:
                            if stream.readline(131073) in (b'',b'STOPPED\n'):break
                    except OSError:pass
                    check(stop)
                packet=line()
                if packet==b'WAIT':continue
                kind,_,raw=packet.partition(b' ')
                data=base64.b64decode(raw,validate=True)
                if kind==b'STEP':update(data.decode())
                elif kind==b'DATA':
                    if out.tell()+len(data)>512*1024**2:raise ValueError('G-код превышает 512 МиБ')
                    digest.update(data)
                    out.write(data)
                elif kind==b'HASH':expected=data
                elif kind==b'DONE':
                    if expected!=digest.digest():raise IOError('Не совпала SHA-256 G-кода')
                    return json.loads(data)
                else:raise IOError('Неизвестный ответ Node')

MODEL='Metadata/model_settings.config'
INFO='Metadata/slice_info.config'
RELS='Metadata/_rels/model_settings.config.rels'
TYPES='[Content_Types].xml'
CONFIG='Metadata/project_settings.config'

def metadata(element):
    return {x.get('key'):x.get('value','') for x in element.findall('metadata')}

def inspect_project(src):
    src=Path(src)
    if src.suffix.lower()!='.3mf' or src.stat().st_size>MAX:
        raise ValueError('Нужен сохранённый проект Bambu Studio .3mf до 95 МиБ')
    with zipfile.ZipFile(src) as z:
        names=z.namelist()
        if len(set(names))!=len(names) or len(names)>10000 or sum(i.file_size for i in z.infolist())>1024**3:
            raise ValueError('Слишком большой архив или повторяющиеся имена файлов')
        if any('..' in n.replace(chr(92),'/').split('/') or n.startswith('/') for n in names):
            raise ValueError('Недопустимый путь в проекте')
        if not {MODEL,CONFIG,TYPES,'3D/3dmodel.model'}.issubset(names):
            raise ValueError('Сохраните модель как проект в Bambu Studio с профилями печати.')
        if max(z.getinfo(n).file_size for n in (MODEL,CONFIG,TYPES))>16*1024**2:
            raise ValueError('Слишком большой файл параметров')
        conf=json.loads(z.read(CONFIG).decode('utf-8-sig'))
        printer=conf.get('printer_settings_id') or conf.get('printer_model')
        if not printer:raise ValueError('Выберите профиль принтера в Bambu Studio.')
        if (isinstance(conf.get('nozzle_diameter'),list) and len(conf['nozzle_diameter'])>1) or re.search(r'\b(H2D|H2C|X2D)\b',str(printer),re.I):
            raise ValueError('Многосопловые принтеры пока не поддерживаются.')
        plates={}
        for i,p in enumerate(ET.fromstring(z.read(MODEL)).findall('plate'),1):
            m=metadata(p)
            idx=int(m.get('plater_id',i))
            if idx!=i:raise ValueError('Пересохраните проект с последовательной нумерацией столов.')
            if p.find('model_instance') is not None:
                plates[idx]=m.get('plater_name','')
        if not plates:raise ValueError('В проекте нет заполненных столов.')
        return str(printer),plates

def gcode_info(path,meta,plate):
    info=meta['slice_info']
    if meta['index']!=plate or info.get('outside') not in (False,0,'false'):
        raise ValueError('Неверный номер стола или траектория за его границами')
    if not info.get('filaments') or any(o.get('skipped') for o in info.get('objects',[])):
        raise ValueError('Нет данных материала или пропущены объекты')
    expected=0
    layers=0
    end=False
    digest=hashlib.sha256()
    md5=hashlib.md5(usedforsecurity=False)
    with path.open('rb') as f:
        for line in f:
            digest.update(line)
            md5.update(line)
            if line.startswith(b'; total layer number:'):
                expected=int(line.split(b':',1)[1])
            elif line.strip()==b'; CHANGE_LAYER':layers+=1
            elif line.strip()==b'; EXECUTABLE_BLOCK_END':end=True
    if not end or not layers or layers!=expected:
        raise ValueError(f'Неполный G-код стола {plate}. Слоёв {layers} из {expected}.')
    return dict(layers=layers,sha256=digest.hexdigest(),md5=md5.hexdigest().upper())

def text(v):
    if isinstance(v,bool):return str(v).lower()
    if isinstance(v,list):return ' '.join(map(str,v))
    return str(v)

def addmeta(parent,key,value):
    ET.SubElement(parent,'metadata',key=key,value=text(value))

def xml(root):
    return ET.tostring(root,encoding='utf-8',xml_declaration=True)

def pack(src,folder,results,stop):
    # Bambu opens an archive with mesh objects as an editable project and may
    # discard the toolpaths. Write its print-only layout, leaving the source intact.
    target=folder/'result.gcode.3mf'
    with zipfile.ZipFile(src) as old,zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED,compresslevel=3) as out:
        model=ET.fromstring(old.read(MODEL))
        for child in list(model):
            if child.tag!='plate':model.remove(child)
        for plate in model.findall('plate'):
            for instance in plate.findall('model_instance'):plate.remove(instance)
        out.writestr('3D/3dmodel.model',b'<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:BambuStudio="http://schemas.bambulab.com/package/2021"><metadata name="Application">BambuStudio-02.08.02.61</metadata><metadata name="BambuStudio:3mfVersion">1</metadata><resources></resources><build></build></model>')
        info=ET.Element('config')
        head=ET.SubElement(info,'header')
        for k,v in [('X-BBL-Client-Type','slicer'),('X-BBL-Client-Version','02.08.02.61')]:
            ET.SubElement(head,'header_item',key=k,value=v)
        rel=ET.Element('Relationships',xmlns='http://schemas.openxmlformats.org/package/2006/relationships')
        if RELS in old.namelist():
            for item in ET.fromstring(old.read(RELS)):
                if not item.get('Type','').endswith('/gcode'):
                    ET.SubElement(rel,'Relationship',item.attrib)
        types=ET.fromstring(old.read(TYPES))
        content=ET.Element('Types',xmlns='http://schemas.openxmlformats.org/package/2006/content-types')
        for item in types:
            ET.SubElement(content,item.tag.split('}')[-1],item.attrib)
        if not any(x.get('Extension')=='gcode' for x in content):
            ET.SubElement(content,'Default',Extension='gcode',ContentType='text/x.gcode')
        for entry in old.infolist():
            check(stop)
            n=entry.filename
            if n not in (CONFIG,'_rels/.rels','Metadata/filament_sequence.json') and not re.fullmatch(r'Metadata/[^/]+\.png',n):continue
            with old.open(entry) as a,out.open(n,'w') as b:
                shutil.copyfileobj(a,b,1024*1024)
        for i,p in enumerate(model.findall('plate'),1):
            for m in p.findall('metadata'):
                if m.get('key')=='gcode_file':p.remove(m)
            if i not in results:
                addmeta(p,'gcode_file','')
                continue
            check(stop)
            row=results[i]
            name=f'plate_{i}.gcode'
            member='Metadata/'+name
            addmeta(p,'gcode_file',member)
            out.write(folder/name,member)
            out.writestr(member+'.md5',row['md5'])
            ET.SubElement(rel,'Relationship',Target='/'+member,Id='pc-gcode-'+str(i),Type='http://schemas.bambulab.com/package/2021/gcode')
            plate=ET.SubElement(info,'plate')
            addmeta(plate,'index',i)
            details=row['slice_info']
            for key in ('printer_model_id','nozzle_diameters','prediction','weight','first_layer_time','outside','support_used','label_object_enabled','support_material_on_wipe_tower','filament_maps'):
                if key in details:addmeta(plate,key,details[key])
            for key,tag in [('objects','object'),('filaments','filament'),('warnings','warning')]:
                for item in details.get(key,[]):
                    ET.SubElement(plate,tag,{k:text(v) for k,v in item.items()})
        for name,root in [(MODEL,model),(INFO,info),(RELS,rel),(TYPES,content)]:
            out.writestr(name,xml(root))
    with zipfile.ZipFile(target) as z:
        if z.testzip():raise IOError('Повреждён выходной 3MF')
        for i,row in results.items():
            sha=hashlib.sha256()
            with z.open(f'Metadata/plate_{i}.gcode') as f:
                while data:=f.read(1024**2):sha.update(data)
            if sha.hexdigest()!=row['sha256']:raise IOError('Ошибка упаковки G-кода')

def run(sources,destination,mode='joint',stop=None,update=print,assign=None):
    """assign maps (project index, plate number) to pc, phone, auto or skip."""
    stop=stop or threading.Event()
    sources=list(map(Path,sources))
    assign=assign or {}
    if mode not in ('joint','phone','pc'):raise ValueError('Неверный режим')
    dest=Path(destination).absolute()
    if dest.exists():raise FileExistsError('Выберите новую папку результата.')
    started=time.monotonic()
    with tempfile.TemporaryDirectory(prefix='.pallas-slice-',dir=dest.parent) as tmp:
        work=Path(tmp)
        result=work/'result'
        result.mkdir()
        projects=[]
        jobs=[]
        for j,source in enumerate(sources):
            check(stop)
            source=Path(source)
            if source.stat().st_size>MAX:raise ValueError('Проект больше 95 МиБ')
            snapshot=work/f'{j}.3mf'
            shutil.copyfile(source,snapshot)
            printer,plates=inspect_project(snapshot)
            folder=result/f'{j+1:02d}-{source.stem[:48]}'
            folder.mkdir()
            if assign and {i for k,i in assign if k==j}!=set(plates):
                raise ValueError('Состав столов изменился. Добавьте проект в очередь заново.')
            rows={}
            projects.append((snapshot,folder,rows,printer))
            for i,name in plates.items():
                choice=assign.get((j,i),'auto')
                if choice=='skip':continue
                if choice not in ('auto','pc','phone'):raise ValueError('Неизвестный исполнитель')
                jobs.append((j,i,name,choice if mode=='joint' else mode))
        if not jobs:raise ValueError('Выберите хотя бы один заполненный стол.')
        if len(jobs)==1 and jobs[0][3]=='auto':
            update('Один стол целиком нарезает смартфон. Ноутбук проверит и упакует результат.')
            jobs[0]=(*jobs[0][:3],'phone')
        prepare(stop,update)
        locks=threading.Lock()
        errors=[]
        pending=list(jobs)
        def worker(device):
            title='Смартфон' if device=='phone' else 'Ноутбук'
            try:
                while True:
                    check(stop)
                    with locks:
                        task=next((x for x in pending if x[3]==device),None)
                        if task is None:task=next((x for x in pending if x[3]=='auto'),None)
                        if task is None:return
                        pending.remove(task)
                    j,i,name,_=task
                    src,folder,rows,printer=projects[j]
                    tag=f'{title} · проект {j+1} · стол {i}'
                    update(tag+' · '+printer)
                    path=folder/f'plate_{i}.gcode'
                    start=time.monotonic()
                    last=[0.]
                    def progress(s):
                        if '%' not in s or time.monotonic()-last[0]>.45:
                            last[0]=time.monotonic()
                            update(tag+' · '+s.removeprefix(f'Стол {i} · '))
                    try:
                        meta=(mobile if device=='phone' else local)(src,i,path,stop,progress)
                    except RuntimeError as exc:
                        if not re.search(r'bad_alloc|out of memory|cannot enlarge memory arrays',str(exc),re.I):
                            raise
                        raise SliceMemoryError(sources[j],i,tag,exc) from exc
                    check(stop)
                    meta.update(gcode_info(path,meta,i))
                    meta.update(device=device,seconds=round(time.monotonic()-start,2),name=name)
                    rows[i]=meta
                    d=meta['slice_info']
                    update(f"{tag} · готово за {meta['seconds']} с · слоёв {meta['layers']} · {d.get('weight','?')} г")
                    warnings=dict.fromkeys(str(w.get('msg',w)) for w in d.get('warnings',[]))
                    for msg in warnings:
                        if msg=='not_support_traditional_timelapse':
                            msg='Обычный режим таймлапса недоступен.'
                        update(tag+' · предупреждение · '+msg)
                    for note in meta.get('notes') or []:
                        if str(note).startswith('every slot loads the same filament'):
                            note='Один материал и цвет. Башня очистки отключена движком.'
                        update(tag+' · '+str(note))
            except Exception as exc:
                with locks:
                    if not errors:errors.append(exc)
                stop.set()
        with ThreadPoolExecutor(2) as pool:
            try:
                futures=[pool.submit(worker,d) for d in ('phone','pc')]
                for future in futures:future.result()
            except BaseException:
                stop.set()
                raise
        if errors:raise errors[0]
        check(stop)
        if sum(len(p[2]) for p in projects)!=len(jobs):raise RuntimeError('Очередь не завершена')
        update('Ноутбук · проверка и упаковка 3MF')
        for src,folder,rows,printer in projects:
            if not rows:
                folder.rmdir()
                continue
            pack(src,folder,rows,stop)
            report=dict(engine='Bambu Studio 2.8.2.61 / slicer-engine-wasm 0.2.0',printer=printer,plates=rows)
            (folder/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
        check(stop)
        if dest.exists():raise FileExistsError(str(dest))
        result.rename(dest)
    return f'Готово · столов {len(jobs)} · {time.monotonic()-started:.1f} с\n{dest}'

if __name__=='__main__':
    p=argparse.ArgumentParser(description='Нарезка проектов Bambu Studio по столам')
    p.add_argument('projects',nargs='+')
    p.add_argument('-o','--output',required=True,help='Новая папка результата')
    p.add_argument('--mode',choices=['joint','phone','pc'],default='joint')
    args=p.parse_args()
    try:print(run(args.projects,args.output,args.mode))
    except Exception as exc:p.exit(1,str(exc)+'\n')

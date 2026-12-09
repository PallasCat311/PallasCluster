"""USB transport and command line for OpenSCAD rendering."""
import argparse
import base64
import hashlib
import io
import os
import re
import subprocess
import struct
import tarfile
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
import core

URL = 'https://registry.npmjs.org/openscad-wasm/-/openscad-wasm-0.0.4.tgz'
ARCHIVE = '45cabca9d75401928fa1b5ab16332b784e33d9697e8111239791fd3590e97207'
ENGINE = '129a861c3acc1070ea88d8806fa3c1f286fc5a6cb96d9252fd6e4f27a88079ab'
CACHE = core.HISTORY.parent / 'openscad-0.0.4.js'
LIMIT = 32 * 1024**2
TOKEN = re.compile(r'//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|\b(?:include|use)\s*<([^>]+)>|\b(import|surface|import_stl|import_dxf)\s*\(\s*(?:file\s*=\s*)?', re.S)
QUOTED = re.compile(r'"([^"\\]+)"\s*[,)]')

def dependencies(source):
    for match in TOKEN.finditer(source):
        if match[1]:
            yield match[1], True
        elif match[2]:
            literal = QUOTED.match(source, match.end())
            if not literal:
                raise ValueError('Укажите относительное имя файла в кавычках для '+match[2])
            yield literal[1], False

def fonts(source):
    """Match literal text fonts on Linux, using OpenSCAD's default family."""
    if not re.search(r'\btext\s*\(',source):
        return []
    families = ['Liberation Sans']
    families.extend(re.findall(r'\bfont\s*=\s*"([^"]+)"',source))
    paths = []
    for family in dict.fromkeys(families):
        if len(family)>256 or len(paths)>24:
            raise ValueError('Слишком много шрифтов или слишком длинное имя')
        path = Path(subprocess.check_output(
            ['fc-match','-f','%{file}','--',family],text=True,timeout=5))
        if path.is_file() and path.suffix.lower() in ('.ttf','.otf','.ttc') and path not in paths:
            paths.append(path)
    return paths

def project(source, root=None):
    source = Path(source).resolve(strict=True)
    root = Path(root).resolve(strict=True) if root else source.parent
    if source.suffix.lower() != '.scad':
        raise ValueError('Выберите исходный файл .scad')
    queue = [(source, True)]
    files = {}
    typefaces = set()
    total = 0
    while queue:
        path, script = queue.pop(0)
        path = Path(os.path.abspath(path))
        if not path.is_relative_to(root) or path.resolve() != path:
            raise ValueError('Файл за пределами проекта или ссылка: '+str(path))
        name = path.relative_to(root).as_posix()
        if name.startswith('__pc_fonts__/'):
            raise ValueError('Имя __pc_fonts__ зарезервировано')
        if name in files:
            continue
        if not path.is_file():
            raise ValueError('Не найден файл проекта: '+name)
        if path.suffix.lower() not in ('.scad','.stl','.off','.amf','.3mf','.svg','.dxf','.png','.dat','.txt','.obj'):
            raise ValueError('Неподдерживаемый тип зависимости: '+name)
        total += path.stat().st_size
        if total > LIMIT or len(files) >= 512:
            raise ValueError('Проект превышает 32 МиБ или 512 файлов')
        data = path.read_bytes()
        files[name] = data
        if script:
            source_text = data.decode('utf-8-sig')
            typefaces.update(fonts(source_text))
            for ref, is_script in dependencies(source_text):
                if Path(ref).is_absolute():
                    raise ValueError('Замените абсолютный путь на относительный: '+ref)
                queue.append((path.parent / ref, is_script))
    for i,path in enumerate(sorted(typefaces)):
        total += path.stat().st_size
        if total > LIMIT or len(files)>=512:
            raise ValueError('Проект со шрифтами превышает лимит')
        files[f'__pc_fonts__/{i}-{path.name}'] = path.read_bytes()
    return files

def engine():
    if CACHE.is_file():
        data = CACHE.read_bytes()
        if hashlib.sha256(data).hexdigest() == ENGINE:
            return data
    with urllib.request.urlopen(URL, timeout=30) as response:
        archive = response.read(16000000)
    if hashlib.sha256(archive).hexdigest() != ARCHIVE:
        raise ValueError('Неверная контрольная сумма архива OpenSCAD')
    with tarfile.open(fileobj=io.BytesIO(archive),mode='r:gz') as package:
        data = package.extractfile('package/openscad.js').read()
    if hashlib.sha256(data).hexdigest() != ENGINE:
        raise ValueError('Неверная контрольная сумма движка')
    CACHE.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=CACHE.parent,delete=False) as tmp:
        tmp.write(data)
    os.replace(tmp.name,CACHE)
    return data

def validate(stream):
    size = stream.tell()
    stream.seek(80)
    count = stream.read(4)
    if len(count)!=4:
        raise ValueError('Неполный заголовок STL')
    n = struct.unpack('<I',count)[0]
    if not n or size != 84+50*n:
        raise ValueError('Пустой или неполный бинарный STL')
    return n

def render(source, destination, stop=None, update=print, root=None):
    stop = stop or threading.Event()
    dest = Path(destination).absolute()
    if dest.suffix.lower() != '.stl':
        raise ValueError('Выберите выходной файл .stl')
    files = project(source,root)
    base = Path(root).resolve() if root else Path(source).resolve().parent
    if any((base/name).resolve()==dest.resolve() for name in files):
        raise ValueError('Нельзя заменить исходный файл проекта')
    for name in files:
        if name.startswith('__pc_fonts__/'):
            update('Шрифт с компьютера · '+name.split('/',1)[1])
    started = time.monotonic()
    def check():
        if stop.is_set():
            raise InterruptedError('Рендер остановлен')
    update(f'Подключение по USB · файлов проекта: {len(files)}')
    tmp = None
    try:
        with core.channel() as (s,f,_):
            s.settimeout(45)
            # Buffered reads keep the binary transfer efficient.
            with s.makefile('rb',buffering=131072) as incoming:
                def line():
                    raw = incoming.readline(131073)
                    if not raw.endswith(b'\n') or len(raw)>131072:
                        raise IOError('Связь прервана. Проверьте USB и обновите Node до версии 0.2.')
                    raw = raw.rstrip(b'\r\n')
                    if raw.startswith(b'FAIL '):
                        raise RuntimeError(base64.b64decode(raw[5:]).decode())
                    return raw
                def send(data):
                    s.sendall(str(len(data)).encode()+b'\n')
                    for i in range(0,len(data),32768):
                        check()
                        s.sendall(base64.b64encode(data[i:i+32768])+b'\n')
                check()
                s.sendall(b'SCAD2\n')
                state = line()
                if state == b'ENGINE':
                    update('Первая настройка · проверка и передача OpenSCAD')
                    send(engine())
                elif state != b'READY':
                    raise RuntimeError('Обновите PallasCluster Node до версии 0.2')
                update('Передача проекта по USB')
                s.sendall(str(len(files)).encode()+b'\n')
                for name,data in files.items():
                    s.sendall(base64.b64encode(name.encode())+b'\n')
                    send(data)
                with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False) as out:
                    tmp = Path(out.name)
                    digest = hashlib.sha256()
                    expected = None
                    while True:
                        if stop.is_set():
                            try:
                                s.settimeout(3)
                                s.sendall(b'CANCEL\n')
                                until=time.monotonic()+3
                                while time.monotonic()<until:
                                    reply=incoming.readline(131073)
                                    if not reply or reply.startswith(b'STOPPED'):
                                        break
                            except OSError:
                                pass
                            check()
                        packet = line()
                        if packet == b'WAIT':
                            continue
                        kind,_,payload = packet.partition(b' ')
                        data = base64.b64decode(payload,validate=True)
                        if kind == b'STEP':
                            update(data.decode())
                        elif kind == b'DATA':
                            if out.tell()+len(data)>256*1024**2:
                                raise ValueError('STL превышает 256 МиБ')
                            digest.update(data)
                            out.write(data)
                        elif kind == b'HASH':
                            expected = data
                        elif kind == b'DONE':
                            log = data.decode()
                            break
                        else:
                            raise ValueError('Неизвестный ответ Node')
                    if expected != digest.digest():
                        raise ValueError("Контрольная сумма STL не совпала")
                    triangles = validate(out)
                    out.flush()
                    os.fsync(out.fileno())
                check()
                os.replace(tmp,dest)
                tmp = None
                return f'Готово · {triangles} треугольников · {time.monotonic()-started:.1f} с включая USB\n{dest}\n\n{log}'
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Рендер OpenSCAD на ноутбуке и Android через USB')
    parser.add_argument('source')
    parser.add_argument('--mode',choices=('phone','pc','joint'),default='phone',help='Телефон, ноутбук или совместный рендер')
    parser.add_argument('--phone-share',type=int,default=50,help='Целевая доля сложности для телефона, от 1 до 99')
    parser.add_argument('-o','--output',required=True)
    parser.add_argument('--root',help='Корневая папка проекта')
    parser.add_argument('--force',action='store_true',help='Разрешить замену существующего STL')
    args = parser.parse_args()
    if Path(args.output).exists() and not args.force:
        parser.error('Файл уже существует. Выберите другое имя или укажите --force.')
    try:
        import joint
        print(joint.run(args.source,args.output,root=args.root,mode=args.mode,share=args.phone_share))
    except Exception as exc:
        parser.exit(1,str(exc)+'\n')

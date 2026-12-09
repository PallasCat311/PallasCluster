"""Run two distinct OpenSCAD subtrees concurrently, then combine closed meshes."""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_EXCEPTION
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import threading
import time

import render
from split_csg import split

JOIN = Path(__file__).resolve().with_name('mesh-join')
NAMES = {'union':'объединение','difference':'вычитание',
         'intersection':'пересечение','hull':'выпуклая оболочка'}

def check(stop):
    if stop.is_set():
        raise InterruptedError('Рендер остановлен')

def process(args,stop):
    check(stop)
    with tempfile.TemporaryFile() as log:
        proc=subprocess.Popen(['nice','-n','8',*args],stdout=log,stderr=subprocess.STDOUT)
        try:
            while proc.poll() is None:
                if stop.wait(.06):
                    check(stop)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
        check(stop)
        log.seek(max(0,log.tell()-16000))
        msg=log.read().decode(errors='replace').strip()
        if proc.returncode or 'ERROR:' in msg:
            raise RuntimeError(msg or f'Ошибка {args[0]} ({proc.returncode})')
        return msg

def local(source,dest,stop,strict=True):
    args=['openscad']
    if strict:
        args.append('--hardwarnings')
    if dest.suffix=='.csg':
        args.extend(['-D','$preview=false'])
    else:
        args.extend(['--export-format','binstl'])
    msg=process(args+['-o',str(dest),str(source)],stop)
    if not dest.is_file():
        raise RuntimeError('OpenSCAD не создал результат. '+msg)
    return msg

def count(path):
    with path.open('rb') as f:
        f.seek(0,2)
        return render.validate(f)

def run(source,destination,stop=None,update=print,root=None,mode='joint',share=50):
    if mode=='phone':
        return render.render(source,destination,stop,update,root)
    if mode not in ('joint','pc'):
        raise ValueError('Неизвестный режим')
    if not shutil.which('openscad'):
        raise RuntimeError('Для этого режима установите OpenSCAD на ноутбук.')
    stop=stop or threading.Event()
    src=Path(source).resolve(strict=True)
    dest=Path(destination).absolute()
    if src.suffix.lower()!='.scad' or dest.suffix.lower()!='.stl':
        raise ValueError('Выберите исходник .scad и результат .stl')
    started=time.monotonic()
    with tempfile.TemporaryDirectory(prefix='.pallas-',dir=dest.parent) as tmp:
        work=Path(tmp)
        result=work/'result.stl'
        if mode=='pc':
            update('Ноутбук · полный рендер OpenSCAD')
            update(local(src,result,stop,strict=False))
        else:
            if not JOIN.is_file():
                raise RuntimeError('Не найден mesh-join. Установите полный пакет PallasCluster.')
            base=Path(root).resolve() if root else src.parent
            update('Ноутбук · раскрытие модулей и циклов OpenSCAD')
            files=render.project(src,base)
            snapshot=work/'project'
            for name,data in files.items():
                if (base/name).resolve()==dest.resolve():
                    raise ValueError('Нельзя заменить исходный файл проекта')
                path=snapshot/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(data)
            model=snapshot/src.relative_to(base)
            tree=work/'model.csg'
            local(model,tree,stop)
            plan=split(tree.read_text(),share)
            update(f'Операция · {NAMES[plan.op]}. Ветвей на ноутбуке: {plan.pc_count}, на телефоне: {plan.phone_count}.')
            update(f'Цель для телефона {share}%, оценка по геометрии {plan.fraction:.0%}.')
            operands=[]
            for code in (plan.pc,plan.phone):
                with tempfile.NamedTemporaryFile(dir=model.parent,suffix='.scad',mode='w',encoding='utf8',delete=False) as f:
                    f.write(code)
                    operands.append(Path(f.name))
            pc,phone=work/'pc.stl',work/'phone.stl'
            def laptop():
                start=time.monotonic()
                update('Ноутбук · расчёт своей части OpenSCAD')
                local(operands[0],pc,stop)
                elapsed=time.monotonic()-start
                update(f'Ноутбук · {count(pc)} треугольников за {elapsed:.2f} с')
                return elapsed
            def mobile():
                start=time.monotonic()
                render.render(operands[1],phone,stop,lambda s:update('Телефон · '+s),snapshot)
                elapsed=time.monotonic()-start
                update(f'Телефон · {count(phone)} треугольников за {elapsed:.2f} с вместе с USB')
                return elapsed
            with ThreadPoolExecutor(2) as pool:
                tasks=[pool.submit(fn) for fn in (mobile,laptop)]
                try:
                    done,_=wait(tasks,return_when=FIRST_EXCEPTION)
                    for future in done:
                        future.result()
                except BaseException:
                    stop.set()
                    raise
            check(stop)
            update('Ноутбук · сборка Manifold и проверка замкнутости STL')
            merge=time.monotonic()
            a,b=(phone,pc) if plan.phone_first else (pc,phone)
            stats=process([str(JOIN),plan.op,str(a),str(b),str(result)],stop)
            if stats.startswith('simplified '):
                update(f'При записи STL устранены узкие грани в пределах допуска {stats.split()[1]}.')
            update(f'Сборка и проверка · {time.monotonic()-merge:.2f} с. Объём {stats.split()[-1]} мм³ (масштаб в мм).')
        triangles=count(result)
        check(stop)
        os.replace(result,dest)
        return f'Готово · {triangles} треугольников · всего {time.monotonic()-started:.2f} с\n{dest}'

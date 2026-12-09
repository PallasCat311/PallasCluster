import os, shutil, socket, secrets, subprocess, time, math, json
from pathlib import Path
from contextlib import contextmanager, nullcontext
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

ROOT = Path(__file__).resolve().parent
ADB = next((str(p) for p in (Path.home()/'Android/Sdk/platform-tools/adb',
            Path(os.getenv('ANDROID_HOME','/nonexistent'))/'platform-tools/adb') if p.is_file()),shutil.which('adb'))
HISTORY = Path(os.getenv('XDG_DATA_HOME') or Path.home()/'.local/share')/'pallascluster/results.jsonl'
CPU = next((s.split(':',1)[1].strip() for s in Path('/proc/cpuinfo').read_text().splitlines() if s.startswith('model name')), 'Linux')
THREADS = min(128,len(os.sched_getaffinity(0)))
RAM = int(Path('/proc/meminfo').read_text().split()[1])/1048576

def cmd(*args,timeout=12):
    p=subprocess.run(args,capture_output=True,text=True,timeout=timeout)
    if p.returncode: raise RuntimeError((p.stderr or p.stdout or 'Ошибка команды').strip()[-320:])
    return p.stdout.strip()

def adb(*args,timeout=12):
    if not ADB: raise RuntimeError('Установите adb или Android SDK Platform Tools')
    return cmd(ADB,'-d',*args,timeout=timeout)

def phone():
    name=adb('shell','getprop','ro.product.model')
    mem=adb('shell','head','-1','/proc/meminfo')
    installed='package:org.pallas.cluster' in adb('shell','pm','list','packages','org.pallas.cluster')
    return name,float(mem.split()[1])/1048576,installed

def local(n):
    check,v=cmd(str(ROOT/'bench'),str(n)).split()
    if check!='232496': raise RuntimeError('Ошибка проверки геометрии Linux')
    return float(v)

@contextmanager
def channel():
    key=secrets.token_hex(16)
    port=int(adb('forward','tcp:0','localabstract:pallas.'+key))
    try:
        msg=adb('shell','am','start','-W','-n','org.pallas.cluster/.Node','--es','session',key)
        if 'Error' in msg: raise RuntimeError(msg)
        deadline=time.monotonic()+12
        while True:
            try:
                s=socket.create_connection(('127.0.0.1',port),timeout=8)
                f=s.makefile('rwb',buffering=0)
                hello=f.readline(128).split()
                if hello: break
                f.close();s.close()
            except OSError:
                if 's' in locals(): s.close()
            if time.monotonic()>deadline: raise RuntimeError('Разблокируйте телефон и проверьте PallasCluster Node')
            time.sleep(.25)
        with s,f:
            if len(hello)!=3 or hello[0]!=b'PC1' or hello[2]!=b'232496' or not 1<=int(hello[1])<=128:
                raise RuntimeError('Несовместимая версия Node или ошибка проверки геометрии')
            yield s,f,int(hello[1])
    finally:
        try: adb('forward','--remove','tcp:'+str(port))
        except Exception: pass

@contextmanager
def remote():
    with channel() as (s,f,n):
        def request(value):
            s.sendall((str(value)+'\n').encode())
            line=f.readline(512).decode().strip()
            if not line: raise RuntimeError('Связь с телефоном прервана')
            if line.startswith('ERR '): raise RuntimeError(line[4:])
            return line
        yield n,lambda n:float(request(n))
        if request('END')!='OK': raise RuntimeError('Нет подтверждения от Node')

def run(mode,rounds,stop,update):
    if mode not in ('both','pc','phone') or rounds not in (5,15,60): raise ValueError('Режим')
    devices={}
    if mode!='phone': devices['pc']=(CPU,THREADS,local)
    name=phone()[0] if mode!='pc' else ''
    result=dict(date=datetime.now().astimezone().isoformat(timespec='seconds'),version=1,rounds=rounds,nodes={})
    with (remote() if name else nullcontext()) as peer, ThreadPoolExecutor(2) as pool:
        if peer: devices['phone']=(name,*peer)
        for k,(model,n,_) in devices.items():
            result['nodes'][k]=dict(model=model,threads=n,single=[],multi=[])
        for phase in ('single','multi'):
            for i in range(rounds):
                if stop.is_set(): raise InterruptedError('Тест остановлен')
                tasks={k:pool.submit(fn,1 if phase=='single' else n) for k,(_,n,fn) in devices.items()}
                for k,t in tasks.items():
                    v=t.result()
                    if not math.isfinite(v) or v<=0: raise ValueError('Некорректный результат')
                    result['nodes'][k][phase].append(v)
                update(json.loads(json.dumps(result)))
                if stop.is_set(): raise InterruptedError('Тест остановлен')
    HISTORY.parent.mkdir(parents=True,exist_ok=True)
    with HISTORY.open('a') as f: f.write(json.dumps(result,ensure_ascii=False)+'\n')
    return result

def history():
    if not HISTORY.exists(): return []
    rows=[]
    for line in HISTORY.read_text().splitlines():
        try: rows.append(json.loads(line))
        except ValueError: pass
    return rows

if __name__=='__main__':
    import sys,threading
    print(json.dumps(run(sys.argv[1],int(sys.argv[2]),threading.Event(),lambda r:None),ensure_ascii=False))

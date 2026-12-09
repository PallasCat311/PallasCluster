#!/usr/bin/python3
import gi, threading, json, statistics, csv
gi.require_version('Gtk','3.0')
from gi.repository import Gtk,Gdk,GLib,GdkPixbuf,Pango
import core as c
import render_ui,slice_ui,sys

CSS=b"""
* {font-family:Inter,"Noto Sans",sans-serif;font-size:14px;color:#e3f2f2;}
textview text,window,dialog,.base {background:#101c21;}
.panel,menubar,menu,popover {background:#192a30;}
.panel {border:1px solid #365157;border-radius:6px;padding:15px;}
.head {background:#103b42;padding:9px 14px;}
button,entry,combobox button {background:#20363c;border:1px solid #466269;border-radius:5px;padding:6px 11px;box-shadow:none;text-shadow:none;}
button:hover,menuitem:hover {background:#21484c;border-color:#61dfce;}
button.primary,button.primary * {background:#61dfce;color:#072c2d;font-weight:bold;border-color:#61dfce;}
button:disabled,button:disabled * {background:#1b292e;color:#83999c;border-color:#31454a;}
.title {font-size:19px;font-weight:bold;}
.sub {font-size:15px;font-weight:bold;}
.muted {color:#a5c7c9;font-size:13px;}
.mint {color:#61dfce;font-weight:bold;}
.blue {color:#a4d8ff;font-weight:bold;}
.foot {background:#183b40;padding:7px 15px;}
progressbar trough,progressbar progress {min-height:5px;background:#20363c;border:0;}
progressbar progress {background:#61dfce;}
separator {background:#365157;min-height:1px;}
"""
def style(w,cls):
    if cls:w.get_style_context().add_class(cls)
    return w
def box(vertical=True,gap=10,cls=None):
    return style(Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL,spacing=gap),cls)
def add(b,w,grow=False):
    b.pack_start(w,grow,grow,0);return w
def label(b,s,cls=None,wrap=False,grow=False):
    w=style(Gtk.Label(label=s,xalign=0),cls)
    if wrap:w.set_line_wrap(True);w.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR);w.set_max_width_chars(28)
    return add(b,w,grow)
def button(b,s,icon,fn,cls=None):
    w=style(Gtk.Button(label=s),cls);w.set_image(Gtk.Image.new_from_icon_name(icon,Gtk.IconSize.BUTTON));w.set_always_show_image(True)
    w.connect('clicked',lambda *_:fn());return add(b,w)
def combo(b,items):
    w=add(b,Gtk.ComboBoxText())
    for i in items:w.append_text(i)
    w.set_active(0);return w
def later(fn,*args):
    def call():fn(*args);return False
    GLib.idle_add(call)
def background(fn,ok,err):
    def go():
        try:r=fn()
        except Exception as e:later(err,str(e))
        else:later(ok,r)
    threading.Thread(target=go,daemon=True).start()
def color(cr,h):
    cr.set_source_rgb(*(int(h[i:i+2],16)/255 for i in (0,2,4)))
def text(cr,x,y,s,col='a5c7c9',size=13):
    color(cr,col);cr.set_font_size(size);cr.move_to(x,y);cr.show_text(s)
def draw(area,cr,r):
    w,h=area.get_allocated_width(),area.get_allocated_height()
    cr.select_font_face('Noto Sans')
    nodes=(r or {}).get('nodes',{})
    top=max([1]+[v for d in nodes.values() for p in ('single','multi') for v in d[p]])*1.08
    left,right=65,w-22
    bottom=h-29
    for i in range(5):
        y=bottom-(bottom-18)*i/4
        color(cr,'294147');cr.set_line_width(1);cr.move_to(left,y);cr.line_to(right,y);cr.stroke()
        text(cr,4,y+4,('%g'%round(top*i/4,1)) if nodes else '—')
    mid=(left+right)/2
    color(cr,'466269');cr.set_dash([4,5]);cr.move_to(mid,12);cr.line_to(mid,bottom);cr.stroke();cr.set_dash([])
    text(cr,left,h-6,'Один поток');text(cr,mid+10,h-6,'Все потоки')
    if not nodes:
        text(cr,max(left,mid-145),h*.44,'Запустите тест для построения графика','e3f2f2',15)
    for k,d in nodes.items():
        col='61dfce' if k=='pc' else 'a4d8ff'
        for j,p in enumerate(('single','multi')):
            vals=d[p]
            if not vals:continue
            color(cr,col);cr.set_line_width(2.4)
            for i,v in enumerate(vals):
                x=left+j*(mid-left)+5+(mid-left-12)*i/(r['rounds']-1)
                y=bottom-(bottom-18)*v/top
                (cr.move_to if i==0 else cr.line_to)(x,y)
            cr.stroke();cr.arc(x,y,3.4,0,6.284);cr.fill()

class Window(Gtk.Window):
    def __init__(self):
        super().__init__(title='PallasCluster')
        self.set_default_size(1100,715);self.set_icon_from_file(str(c.ROOT/'icon.svg'))
        self.connect('delete-event',self.close)
        self.busy=self.scanning=self.ready=False;self.row=None;self.stop=threading.Event()
        outer=box(gap=0);self.add(outer)
        bar=add(outer,box(False,12,'head'))
        add(bar,Gtk.Image.new_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(str(c.ROOT/'icon.svg'),35,35,True)))
        label(bar,'PallasCluster','title');label(bar,'/   0.4.1','muted',grow=True)
        self.scad=button(bar,'OpenSCAD','applications-engineering-symbolic',lambda:render_ui.open_window(self),'primary')
        self.bambu=button(bar,'Bambu Studio','view-list-symbolic',lambda:slice_ui.open_window(self),'primary')
        self.install=button(bar,'Установить APK','package-x-generic-symbolic',self.install_apk)
        self.export=button(bar,'Экспорт CSV','document-save-as-symbolic',self.save)
        button(bar,'Подключение','help-browser-symbolic',self.help)
        body=add(outer,box(False,14),True);body.set_border_width(14)
        side=add(body,box(gap=12));side.set_size_request(285,-1)
        devices=add(side,box(cls='panel'))
        label(devices,'Устройства','sub')
        label(devices,'●   Ноутбук','mint');label(devices,c.CPU,wrap=True)
        label(devices,f'{c.THREADS} потоков   ·   {c.RAM:.1f} ГиБ ОЗУ','muted')
        add(devices,Gtk.Separator())
        self.mobile=label(devices,'○   Смартфон','blue',True)
        self.detail=label(devices,'Поиск по USB…','muted',True)
        settings=add(side,box(cls='panel'))
        label(settings,'Параметры теста','sub')
        label(settings,'Участники','muted')
        self.mode=combo(settings,['Оба устройства','Только ноутбук','Только смартфон'])
        label(settings,'Длительность двух серий','muted')
        self.duration=combo(settings,['10 с   ·   Быстрый','30 с   ·   Обычный','120 с   ·   Длительный'])
        self.duration.set_active(1)
        self.start=button(settings,'Запустить тест','media-playback-start-symbolic',self.run,'primary')
        self.cancel=button(settings,'Остановить','media-playback-stop-symbolic',self.stop.set)
        self.mode.connect('changed',lambda *_:self.controls())
        main=add(body,box(gap=12),True)
        history=add(main,box(False))
        label(history,'Результаты','title',grow=True)
        self.history=combo(history,[]);self.history.connect('changed',self.select)
        chart=add(main,box(cls='panel'),True)
        label(chart,'Расчёт геометрии   ·   млн точек/с','sub')
        legend=add(chart,box(False,22));label(legend,'━  Ноутбук','mint');label(legend,'━  Смартфон','blue')
        self.canvas=add(chart,Gtk.DrawingArea(),True);self.canvas.set_size_request(420,170)
        self.canvas.connect('draw',lambda a,cr:draw(a,cr,self.row))
        self.progress=add(chart,Gtk.ProgressBar())
        table=add(main,box(cls='panel'))
        grid=add(table,Gtk.Grid(column_spacing=16,row_spacing=10))
        self.cells=[]
        for i in range(3):
            cells=[]
            for j,s in enumerate(['Устройство','1 поток','Все потоки','Потоков']):
                cell=style(Gtk.Label(label=s if i==0 else '—',xalign=0 if j==0 else 1),'muted' if not i else ('mint' if i==1 else 'blue'))
                if not j:cell.set_hexpand(True);cell.set_ellipsize(Pango.EllipsizeMode.END)
                grid.attach(cell,j,i,1,1);cells.append(cell)
            self.cells.append(cells)
        self.summary=label(table,'','muted',True);self.summary.set_max_width_chars(70)
        self.status=label(outer,'Поиск устройств…','foot');self.status.set_ellipsize(Pango.EllipsizeMode.END)
        self.reload();self.controls();self.scan();GLib.timeout_add_seconds(4,self.scan)
    def close(self,*_):
        if self.busy:self.stop.set();self.note('Дождитесь завершения операции и закройте окно');return True
        Gtk.main_quit();return False
    def note(self,s):
        self.status.set_text(s.replace('\n',' '));self.status.set_tooltip_text(s)
    def controls(self):
        for w in (self.mode,self.duration,self.install,self.history,self.scad,self.bambu):w.set_sensitive(not self.busy)
        self.start.set_sensitive(not self.busy and (self.ready or self.mode.get_active()==1))
        self.cancel.set_sensitive(self.busy and not getattr(self,'installing',False))
        self.export.set_sensitive(bool(self.row) and not self.busy)
    def scan(self):
        if not self.busy and not self.scanning:
            self.scanning=True;background(c.phone,self.connected,lambda e:self.connected(None,e))
        return True
    def connected(self,data,error=''):
        self.scanning=False;self.ready=bool(data and data[2])
        self.mobile.set_text('●   '+data[0] if data else '○   Смартфон')
        if data:s=f'USB   ·   {data[1]:.1f} ГиБ ОЗУ\n'+('PallasCluster Node установлен' if self.ready else 'Установите APK на телефон')
        elif 'unauthorized' in error:s='Подтвердите отладку на экране телефона'
        elif 'no permissions' in error:s='Нет прав USB. Проверьте правила udev и перезапустите ADB.'
        elif 'more than one' in error:s='Оставьте один телефон на USB'
        elif 'no device' in error:s='Подключите телефон по USB и разрешите отладку'
        else:s=error[:145]
        self.detail.set_text(s);self.detail.set_tooltip_text(error or s)
        if self.status.get_text()=='Поиск устройств…':self.note('Готово   ·   USB проверяется автоматически')
        self.controls()
    def reload(self):
        self.rows=c.history()[::-1];self.history.remove_all()
        for r in self.rows:self.history.append_text(r['date'][:19].replace('T','   ')+'   ·   '+str(2*r['rounds'])+' с')
        if not self.rows:self.history.append_text('Нет сохранённых тестов')
        self.history.set_active(0)
    def select(self,*_):
        i=self.history.get_active()
        if i>=0:self.render(self.rows[i] if self.rows else None)
    def render(self,r):
        self.row=r;self.canvas.queue_draw()
        nodes=r['nodes'] if r else {};fraction=0
        for i,k in enumerate(('pc','phone'),1):
            d=nodes.get(k);values=['Ноутбук' if i==1 else 'Смартфон','—','—','—']
            if d:
                fraction=(len(d['single'])+len(d['multi']))/(2*r['rounds'])
                values=[d['model']]+[f'{statistics.mean(d[p]):.1f}' if d[p] else '—' for p in ('single','multi')]+[str(d['threads'])]
            for cell,v in zip(self.cells[i],values):cell.set_text(v);cell.set_tooltip_text(v)
        self.progress.set_fraction(fraction)
        s='Средняя скорость по серии замеров. Чем выше значение, тем быстрее расчёт.'
        if len(nodes)==2 and nodes['phone']['multi']:
            ratio=statistics.mean(nodes['phone']['multi'])/statistics.mean(nodes['pc']['multi'])
            s=f'На всех потоках скорость телефона составляет {ratio:.0%} от скорости ноутбука в этом тесте.'
        self.summary.set_text(s)
        if self.busy:self.note(f'Расчёт геометрии   ·   {fraction:.0%}   ·   Не отключайте USB')
        self.controls()
    def finish(self,s):
        self.busy=self.installing=False;self.reload();self.note(s);self.controls();self.scan()
    def run(self):
        mode=('both','pc','phone')[self.mode.get_active()];n=(5,15,60)[self.duration.get_active()]
        self.stop.clear();self.busy=True;self.render(None);self.note('Подготовка теста…')
        background(lambda:c.run(mode,n,self.stop,lambda r:later(self.render,r)),lambda _:self.finish('Тест завершён   ·   Результат сохранён'),self.finish)
    def choose(self,title,save):
        d=Gtk.FileChooserNative.new(title,self,Gtk.FileChooserAction.SAVE if save else Gtk.FileChooserAction.OPEN,'Сохранить' if save else 'Установить','Отмена')
        if save:d.set_current_name('PallasCluster.csv');d.set_do_overwrite_confirmation(True)
        else:
            f=Gtk.FileFilter();f.add_pattern('*.apk');d.add_filter(f)
        path=d.get_filename() if d.run()==Gtk.ResponseType.ACCEPT else None
        d.destroy();return path
    def install_apk(self):
        path=self.choose('Выберите доверенный APK для установки на USB-устройство',False)
        if path:
            self.busy=self.installing=True;self.controls();self.note('Установка APK…')
            background(lambda:c.adb('install','-r',path,timeout=100),lambda _:self.finish('APK установлен'),self.finish)
    def save(self):
        path=self.choose('Экспорт измерений',True)
        if not path:return
        try:
            with open(path,'w',encoding='utf-8-sig',newline='') as f:
                out=csv.writer(f);out.writerow(['date','device','model','threads','sample','million_points_per_s'])
                for k,d in self.row['nodes'].items():
                    for p in ('single','multi'):
                        for i,v in enumerate(d[p],1):out.writerow([self.row['date'],k,d['model'],1 if p=='single' else d['threads'],i,v])
            self.note('Сохранено   ·   '+path)
        except OSError as e:self.note(str(e))
    def help(self):
        d=Gtk.MessageDialog(transient_for=self,modal=True,buttons=Gtk.ButtonsType.CLOSE,text='Подключение Android по USB')
        d.format_secondary_text('1. В настройках телефона нажмите семь раз на номер сборки. В меню разработчика включите отладку по USB.\n\n2. Подключите кабель передачи данных. Разблокируйте телефон и подтвердите доверие своему компьютеру.\n\n3. Установите PallasCluster Node через кнопку «Установить APK». Оставьте телефон разблокированным и запустите тест.\n\nПосле работы можно отключить отладку. Объём ОЗУ показан по данным ОС. Тест измеряет скорость обработки точек объёмной сетки. Для рендера нажмите «OpenSCAD», выберите .scad и путь к STL. Выберите совместный расчёт или одно устройство. Для нарезки выберите «Bambu Studio» и добавьте проект .3mf. Нужен Node 0.4.')
        d.run();d.destroy()

def main():
    GLib.set_prgname('pallascluster')
    Gtk.Settings.get_default().set_property('gtk-application-prefer-dark-theme',True)
    p=Gtk.CssProvider();p.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),p,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    win=Window();win.show_all()
    if len(sys.argv)>1:
        ui=slice_ui if sys.argv[1].lower().endswith('.3mf') else render_ui
        ui.open_window(win,sys.argv[1])
    Gtk.main()
if __name__=='__main__':main()

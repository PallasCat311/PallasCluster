from pathlib import Path
import subprocess
import threading
import time
from gi.repository import Gtk, GLib, Gio
import render

def open_window(parent, source=None):
    # Reuse the main window's controls and Argon palette.
    from app import box, add, label, button, background, later
    win = Gtk.Window(title='OpenSCAD · PallasCluster', transient_for=parent, modal=True)
    win.set_default_size(760,580)
    win.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)
    win.set_destroy_with_parent(True)
    win.busy = False
    stop = threading.Event()
    outer = box(gap=0)
    win.add(outer)
    head = add(outer,box(False,12,'head'))
    label(head,'OpenSCAD','title')
    label(head,'/   Рендер на смартфоне','muted',grow=True)
    label(head,'USB   →   STL','mint')
    body = add(outer,box(gap=12),True)
    body.set_border_width(15)
    form = add(body,box(gap=8,cls='panel'))
    top = add(form,box(False))
    label(top,'Файлы проекта','sub',grow=True)
    entries = []
    def select(path,example=False):
        path = Path(path).resolve()
        dest = (Path.home() if example else path.parent)/(path.stem+'-pixel.stl')
        for field,value in zip(entries,(path,path.parent,dest)):
            field.set_text(str(value))
            field.set_position(-1)
        folder.set_sensitive(False)
    def edit():
        path=Path(entries[0].get_text()).expanduser().absolute()
        if not path.is_file() or path.suffix.lower()!='.scad':
            status.set_text('Сначала выберите исходную модель .scad.')
            return
        try:
            subprocess.Popen(['openscad',str(path)])
            status.set_text('Сохраните изменения в OpenSCAD перед отправкой на телефон.')
        except OSError as exc:
            status.set_text(str(exc))
    button(top,'Открыть в OpenSCAD','document-edit-symbolic',edit)
    button(top,'Пример модели','document-new-symbolic',
           lambda:select(Path(__file__).parent/'examples/plate.scad',True))
    def choose(i):
        action = (Gtk.FileChooserAction.OPEN,Gtk.FileChooserAction.SELECT_FOLDER,Gtk.FileChooserAction.SAVE)[i]
        dialog = Gtk.FileChooserNative.new(titles[i],win,action,'Выбрать','Отмена')
        current = Path(entries[i].get_text()).expanduser()
        if current.parent.is_dir():
            dialog.set_current_folder(str(current.parent.absolute()))
        if i==2:
            dialog.set_current_name(current.name or 'result.stl')
        if i==0:
            filt=Gtk.FileFilter()
            filt.set_name('OpenSCAD (*.scad)')
            filt.add_pattern('*.[sS][cC][aA][dD]')
            dialog.add_filter(filt)
        if dialog.run()==Gtk.ResponseType.ACCEPT:
            path=dialog.get_filename()
            if i==0:
                select(path)
            else:
                if i==2 and not path.lower().endswith('.stl'):
                    path+='.stl'
                entries[i].set_text(path)
        dialog.destroy()
    titles=('Модель .scad','Папка проекта','Результат .stl')
    for i,title in enumerate(titles):
        row=add(form,box(False))
        label(row,title).set_size_request(135,-1)
        field=add(row,Gtk.Entry(),True)
        field.set_placeholder_text(('Выберите сохранённую модель','Граница поиска зависимостей','Куда сохранить сетку')[i])
        field.set_alignment(1)
        field.connect('changed',lambda e:e.set_tooltip_text(e.get_text()))
        entries.append(field)
        button(row,'Обзор…','folder-open-symbolic',lambda i=i:choose(i))
    note=label(form,'По USB передаются модель, локальные зависимости и шрифты для текста. При первой настройке компьютер загружает движок OpenSCAD из npm. Оставьте телефон разблокированным.','muted',True)
    note.set_max_width_chars(85)
    log=add(body,box(cls='panel'),True)
    label(log,'Журнал OpenSCAD','sub')
    scroll=add(log,Gtk.ScrolledWindow(),True)
    scroll.set_min_content_height(125)
    view=Gtk.TextView(editable=False,cursor_visible=False,wrap_mode=Gtk.WrapMode.WORD_CHAR)
    view.set_left_margin(8)
    view.set_top_margin(6)
    scroll.add(view)
    buf=view.get_buffer()
    def append(s):
        buf.insert(buf.get_end_iter(),s+'\n')
        view.scroll_to_iter(buf.get_end_iter(),0,False,0,0)
    progress=add(body,Gtk.ProgressBar())
    row=add(body,box(False))
    folder=button(row,'Папка результата','folder-symbolic',lambda:Gio.AppInfo.launch_default_for_uri(win.result.parent.as_uri(),None))
    folder.set_sensitive(False)
    label(row,'',grow=True)
    cancel=button(row,'Остановить','media-playback-stop-symbolic',stop.set)
    cancel.set_sensitive(False)
    start=button(row,'Рендер на смартфоне','media-playback-start-symbolic',lambda:run(),'primary')
    status=label(outer,'Выберите модель или откройте пример.','foot')
    def tick():
        if not win.busy:
            return False
        progress.pulse()
        stage='Остановка…' if stop.is_set() else win.stage
        status.set_text(f'{stage}   ·   {int(time.monotonic()-win.started)} с')
        return True
    def stage(s):
        win.stage=s
        append(s)
    def finish(ok,msg):
        win.busy=False
        form.set_sensitive(True)
        start.set_sensitive(True)
        cancel.set_sensitive(False)
        folder.set_sensitive(ok)
        progress.set_fraction(1 if ok else 0)
        append(msg)
        status.set_text(msg.splitlines()[0][:84] if ok else 'Рендер прерван. Подробности в журнале.')
        if ok:
            parent.note(msg.splitlines()[0])
    def run():
        if win.busy:
            return
        src,root,dest=[Path(e.get_text()).expanduser().absolute() for e in entries]
        if not src.is_file() or not root.is_dir() or dest.suffix.lower()!='.stl' or not dest.parent.is_dir():
            status.set_text('Проверьте модель, папку проекта и путь к STL.')
            return
        if dest.exists():
            d=Gtk.MessageDialog(transient_for=win,modal=True,buttons=Gtk.ButtonsType.YES_NO,text='Заменить существующий STL после успешного рендера?')
            d.format_secondary_text(str(dest))
            answer=d.run()
            d.destroy()
            if answer!=Gtk.ResponseType.YES:
                return
        win.result=dest
        win.busy=True
        stop.clear()
        buf.set_text('')
        form.set_sensitive(False)
        start.set_sensitive(False)
        folder.set_sensitive(False)
        cancel.set_sensitive(True)
        win.started=time.monotonic()
        win.stage='Проверка проекта'
        GLib.timeout_add(180,tick)
        background(lambda:render.render(src,dest,stop,lambda s:later(stage,s),root),
                   lambda s:finish(True,s),lambda s:finish(False,s))
    def closing(*_):
        if win.busy:
            stop.set()
            return True
        return False
    win.connect('delete-event',closing)
    if source:
        select(source)
    win.show_all()
    return win

"""Desktop queue for independent Bambu Studio plates."""
from pathlib import Path
import shutil
import subprocess
import threading
import time
from gi.repository import Gtk, Gio, GLib, Pango
import slicer

def studio(path):
    exe=shutil.which('bambu-studio') or shutil.which('BambuStudio')
    cmd=[exe] if exe else ['flatpak','run',slicer.APP]
    subprocess.Popen(cmd+[str(Path(path).absolute())])

def open_window(parent,source=None):
    from app import box,add,label,button,combo,background,later
    win=Gtk.Window(title='Bambu Studio · PallasCluster',transient_for=parent,modal=True)
    win.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)
    win.set_default_size(910,700)
    win.set_destroy_with_parent(True)
    win.busy=False
    stop=threading.Event()
    projects=[]
    rows={}
    outputs=[]
    outer=box(gap=0)
    win.add(outer)
    head=add(outer,box(False,12,'head'))
    label(head,'Bambu Studio','title')
    label(head,'/   Нарезка по столам','muted',grow=True)
    label(head,'3MF   →   G-код','mint')
    body=add(outer,box(gap=10),True)
    body.set_border_width(14)
    form=add(body,box(gap=8,cls='panel'))
    tools=add(form,box(False))
    button(tools,'Добавить 3MF','document-open-symbolic',lambda:choose(),'primary')
    button(tools,'Пример','document-new-symbolic',lambda:load(Path(__file__).parent/'examples/two-plates.3mf'))
    button(tools,'Очистить','edit-clear-symbolic',lambda:clear())
    label(tools,'',grow=True)
    button(tools,'Открыть исходник','document-edit-symbolic',lambda:launch(projects[-1] if projects else None))
    scroller=add(form,Gtk.ScrolledWindow(),True)
    scroller.set_min_content_height(120)
    scroller.set_max_content_height(220)
    scroller.set_propagate_natural_height(True)
    grid=Gtk.Grid(column_spacing=12,row_spacing=6)
    grid.set_border_width(8)
    scroller.add(grid)
    location=add(form,box(False))
    label(location,'Папка результатов')
    dest=add(location,Gtk.Entry(),True)
    dest.set_text(str(Path.home()/'Documents'))
    dest.set_alignment(1)
    button(location,'Обзор…','folder-symbolic',lambda:choose(True))
    note=label(form,'Авто распределяет целые столы по мере освобождения устройств. Единственный стол по умолчанию получает телефон. Для одновременной работы добавьте ещё один стол или проект.','muted',True)
    note.set_max_width_chars(100)
    info=add(body,box(cls='panel'),True)
    label(info,'Журнал   ·   движок Bambu Studio 2.8.2.61 (WebAssembly)','sub')
    scroll=add(info,Gtk.ScrolledWindow(),True)
    scroll.set_min_content_height(100)
    log=Gtk.TextView(editable=False,cursor_visible=False,wrap_mode=Gtk.WrapMode.WORD_CHAR)
    log.set_left_margin(8)
    log.set_top_margin(5)
    scroll.add(log)
    buf=log.get_buffer()
    warning=label(info,'Настройки новых версий могут отличаться. Перед печатью проверьте профиль, материал, предупреждения и траектории в Bambu Studio. Автоотправки на принтер нет.','muted',True)
    warning.set_max_width_chars(105)
    progress=add(body,Gtk.ProgressBar())
    row=add(body,box(False))
    folder=button(row,'Папка','folder-open-symbolic',lambda:Gio.AppInfo.launch_default_for_uri(outputs[0].parent.parent.as_uri(),None))
    result=add(row,Gtk.ComboBoxText(),True)
    preview=button(row,'В Bambu Studio','document-open-symbolic',lambda:launch(outputs[result.get_active()]))
    cancel=button(row,'Остановить','media-playback-stop-symbolic',stop.set)
    start=button(row,'Нарезать','media-playback-start-symbolic',lambda:run(),'primary')
    status=label(outer,'Добавьте сохранённые проекты Bambu Studio. Для нарезки на телефоне нужен Node 0.4.','foot')
    status.set_ellipsize(Pango.EllipsizeMode.END)
    def append(s):
        buf.insert(buf.get_end_iter(),str(s)+'\n')
        log.scroll_to_iter(buf.get_end_iter(),0,False,0,0)
    def fail(e):
        status.set_text(str(e).splitlines()[0] if str(e) else 'Ошибка')
        append(e)
    def launch(path):
        if not path:
            fail('Сначала добавьте проект.')
            return
        try:studio(path)
        except OSError as exc:fail(exc)
    def controls():
        form.set_sensitive(not win.busy)
        start.set_sensitive(bool(rows) and not win.busy)
        cancel.set_sensitive(win.busy)
        for w in (folder,result,preview):w.set_sensitive(bool(outputs) and not win.busy)
    def cell(value,col,line,expand=False):
        w=Gtk.Label(label=value,xalign=0)
        w.set_hexpand(expand)
        w.set_ellipsize(Pango.EllipsizeMode.END)
        w.set_tooltip_text(value)
        w.set_max_width_chars(32)
        grid.attach(w,col,line,1,1)
    def reset_results():
        outputs.clear()
        result.remove_all()
        progress.set_fraction(0)
    def clear():
        for child in grid.get_children():grid.remove(child)
        projects.clear()
        rows.clear()
        reset_results()
        for i,s in enumerate(('Проект','Стол','Профиль принтера','Исполнитель')):
            cell(s,i,0,i in (0,2))
        grid.show_all()
        controls()
    def load(path):
        try:
            path=Path(path).resolve()
            printer,plates=slicer.inspect_project(path)
            if path in projects:raise ValueError('Проект уже в очереди')
            j=len(projects)
            projects.append(path)
            reset_results()
            for index,name in plates.items():
                line=len(rows)+1
                cell(path.name,0,line,True)
                cell(f'{index}  {name}',1,line)
                cell(printer,2,line,True)
                choice=Gtk.ComboBoxText()
                for s in ('Авто','Ноутбук','Смартфон','Пропустить'):choice.append_text(s)
                choice.set_active(0)
                grid.attach(choice,3,line,1,1)
                rows[j,index]=choice
            grid.show_all()
            controls()
            status.set_text(f'Проектов {len(projects)}   ·   Столов {len(rows)}')
        except Exception as exc:fail(exc)
    def choose(directory=False):
        action=Gtk.FileChooserAction.SELECT_FOLDER if directory else Gtk.FileChooserAction.OPEN
        d=Gtk.FileChooserNative.new('Папка результатов' if directory else 'Проекты Bambu Studio',win,action,'Выбрать','Отмена')
        if not directory:
            d.set_select_multiple(True)
            f=Gtk.FileFilter()
            f.set_name('Проекты 3MF')
            f.add_pattern('*.3[mM][fF]')
            d.add_filter(f)
        if d.run()==Gtk.ResponseType.ACCEPT:
            if directory:dest.set_text(d.get_filename())
            else:
                for path in d.get_filenames():load(path)
        d.destroy()
    def tick():
        if not win.busy:return False
        progress.pulse()
        status.set_text(('Остановка' if stop.is_set() else 'Нарезка')+f'   ·   {int(time.monotonic()-win.started)} с')
        return True
    def finish(ok,msg):
        win.busy=False
        if ok:
            outputs.extend(sorted(win.target.glob('*/result.gcode.3mf')))
            for f in outputs:result.append_text(f.parent.name)
            result.set_active(0)
            progress.set_fraction(1)
            status.set_text(msg.splitlines()[0])
            append(msg)
        else:
            progress.set_fraction(0)
            fail(msg)
        controls()
    def run():
        parent_dir=Path(dest.get_text()).expanduser().absolute()
        if not parent_dir.is_dir():
            fail('Выберите существующую папку результатов.')
            return
        win.target=parent_dir/time.strftime('PallasSlice-%Y%m%d-%H%M%S')
        choices={k:('auto','pc','phone','skip')[w.get_active()] for k,w in rows.items()}
        win.busy=True
        win.started=time.monotonic()
        stop.clear()
        reset_results()
        controls()
        buf.set_text('')
        GLib.timeout_add(200,tick)
        sources=list(projects)
        def execute():
            try:
                return slicer.run(sources,win.target,stop=stop,update=lambda s:later(append,s),assign=choices)
            except slicer.SliceMemoryError as exc:
                return exc
        def completed(value):
            if not isinstance(value,slicer.SliceMemoryError):
                finish(True,value)
                return
            finish(False,str(value))
            dialog=Gtk.MessageDialog(transient_for=win,modal=True,message_type=Gtk.MessageType.WARNING,
                                     text='Движку нарезки не хватило памяти')
            dialog.format_secondary_text(
                'У движка PallasCluster на телефоне и ноутбуке лимит около 4 ГиБ на стол. '
                'Результат очереди не сохранён.\n\n'
                f'Открыть «{value.source.name}» в настольной Bambu Studio? '
                f'Проверьте настройки и запустите нарезку стола {value.plate} заново.')
            dialog.add_button('Закрыть',Gtk.ResponseType.CANCEL)
            dialog.add_button('Открыть в Bambu Studio',Gtk.ResponseType.OK)
            response=dialog.run()
            dialog.destroy()
            if response==Gtk.ResponseType.OK:launch(value.source)
        background(execute,completed,lambda s:finish(False,s))
    def closing(*_):
        if win.busy:
            stop.set()
            return True
        return False
    win.connect('delete-event',closing)
    clear()
    append('При первом запуске компьютер скачает движок и профили с GitHub. Проекты остаются на ваших устройствах. Для USB оставьте телефон разблокированным.')
    if source:load(source)
    win.show_all()
    return win

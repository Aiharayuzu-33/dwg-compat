"""Windows batch window. Tk dispatches all UI work on the main thread."""
from argparse import Namespace
import ctypes as ct
from ctypes import wintypes as wt
import os
from pathlib import Path
from queue import SimpleQueue
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox


def accept_drop(root, add):
    shell = ct.WinDLL('shell32')
    comctl = ct.WinDLL('comctl32')
    word, signed = ct.c_size_t, ct.c_ssize_t
    callback = ct.WINFUNCTYPE(signed, wt.HWND, wt.UINT, word, signed, word, word)
    comctl.DefSubclassProc.argtypes = [wt.HWND, wt.UINT, word, signed]
    comctl.DefSubclassProc.restype = signed
    comctl.SetWindowSubclass.argtypes = [wt.HWND, callback, word, word]
    comctl.RemoveWindowSubclass.argtypes = [wt.HWND, callback, word]
    shell.DragAcceptFiles.argtypes = [wt.HWND, wt.BOOL]
    shell.DragQueryFileW.argtypes = [wt.HANDLE, wt.UINT, wt.LPWSTR, wt.UINT]
    shell.DragFinish.argtypes = [wt.HANDLE]

    drops = SimpleQueue()

    def pump():
        while not drops.empty():
            add(drops.get())
        root.after(120, pump)

    @callback
    def handler(hwnd, msg, wp, lp, key, data):
        if msg == 0x233:  # WM_DROPFILES
            paths = []
            try:
                for i in range(shell.DragQueryFileW(wp, 0xffffffff, None, 0)):
                    size = 1 + shell.DragQueryFileW(wp, i, None, 0)
                    buf = ct.create_unicode_buffer(size)
                    if shell.DragQueryFileW(wp, i, buf, size):
                        paths.append(buf.value)
            finally:
                shell.DragFinish(wp)
            drops.put(paths)
            return 0
        if msg == 0x82:  # WM_NCDESTROY
            comctl.RemoveWindowSubclass(hwnd, handler, key)
        return comctl.DefSubclassProc(hwnd, msg, wp, lp)

    root.update_idletasks()
    hwnd = int(root.frame(), 0)
    root.drop_handler = handler
    if not comctl.SetWindowSubclass(hwnd, handler, 1, 0):
        return False
    shell.DragAcceptFiles(hwnd, True)
    pump()
    return True


MODES = {
    "auto": ("自动处理", "如果 DWG 里的尺寸箭头、引线或角度圆弧看不见，工具会尝试让它们重新显示。\n如果添加的是 CAXA 图纸（EXB）或 DXF 文件，工具会将它另存为 DWG。"),
    "quick": ("只转换格式或版本", "旧版软件打不开图纸时，选一个较早的 DWG 版本再转换。\n可以添加 EXB、DXF 或 DWG。原来就是 DWG 的图纸会保留标注和线宽。"),
    "compat": ("修复 DWG 标注", "如果换个软件打开 DWG 后只剩尺寸数字，看不见箭头或引线，可以试试这个模式。\n只支持 DWG。转换后，修改轮廓时尺寸数字不会自动更新。"),
}
WEIGHTS = {"auto": "自动区分粗细线", "preserve": "保留原线宽"}


def result_status(item):
    reason = item.get("lineweight_status")
    if reason == "matched":
        text = f"已加粗 {item['lineweights']['thick']} 条轮廓线"
        return text + ("，请看提示" if item["warnings"] else "")
    if reason == "unrecognized":
        return "未识别到 SW 标记，未加粗"
    if reason == "noedges":
        return "未找到匹配的轮廓线，未加粗"
    if reason == "protected":
        return "轮廓受保护或已有宽度，未加粗"
    if item["warnings"]:
        return "已保存，请查看下方提示"
    return "已按选择保留原线宽" if reason == "manual" else "已通过校验"


def dark_mode():
    try:
        import winreg
        key = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as settings:
            return winreg.QueryValueEx(settings, "AppsUseLightTheme")[0] == 0
    except (ImportError, OSError):
        return False


FONT = "Microsoft YaHei UI"
DARK = dark_mode()
if DARK:
    BG, SURFACE, BORDER, SUBTLE, HOVER = "#18191b", "#1e1f21", "#343537", "#26272a", "#343539"
    INK, MUTED, PRIMARY, DIM, PRESSED = "#f0f0f0", "#bdbec1", "#f4f4f4", "#555555", "#d8d8d8"
    BAD, OK, WARN = "#ff948b", "#69d5a4", "#eabe77"
else:
    BG, SURFACE, BORDER, SUBTLE, HOVER = "#f7f7f7", "#ffffff", "#e4e4e4", "#f1f1f1", "#eaeaea"
    INK, MUTED, PRIMARY, DIM, PRESSED = "#202020", "#686868", "#1b1b1b", "#cdcdcd", "#404040"
    BAD, OK, WARN = "#b93429", "#087c57", "#925000"


def rounded(c,x,y,r,b,radius,fill,edge=""):
    d=radius
    return c.create_polygon(x+d,y,r-d,y,r,y,r,y+d,r,b-d,r,b,r-d,b,x+d,b,
                            x,b,x,b-d,x,y+d,x,y, smooth=True, splinesteps=24,
                            fill=fill,outline=edge)


class Button(tk.Canvas):
    def __init__(self,parent,text,command,width=104,kind="plain",height=38):
        width,height=px(width),px(height)
        super().__init__(parent,width=width,height=height,bg=parent.cget('bg'),
                         highlightthickness=0,bd=0,takefocus=1,cursor="hand2")
        self.text,self.command,self.kind=text,command,kind
        self.w,self.h=width,height
        self.selected=self.hover=self.disabled=False
        self.bind("<Enter>",lambda e: self.paint(True))
        self.bind("<Leave>",lambda e: self.paint(False))
        self.bind("<ButtonRelease-1>",lambda e:self.invoke() if 0<=e.x<width and 0<=e.y<height else None)
        self.bind("<space>",lambda e:self.invoke())
        self.bind("<Return>",lambda e:self.invoke())
        self.bind("<FocusIn>",lambda e:self.paint())
        self.bind("<FocusOut>",lambda e:self.paint())
        self.paint()

    def invoke(self):
        if not self.disabled:
            self.command()

    def config(self,**kw):
        if "state" in kw:
            self.disabled=kw["state"]=="disabled"
            self.configure(cursor="arrow" if self.disabled else "hand2",takefocus=int(not self.disabled))
        self.text=kw.get("text",self.text)
        self.selected=kw.get("selected",self.selected)
        self.paint()

    def paint(self,hover=None):
        if hover is not None:
            self.hover=hover
        self.delete("all")
        w,h=self.w,self.h
        active=self.hover and not self.disabled
        bg,fg,edge=SURFACE,INK,BORDER
        if self.kind=="primary":
            bg,fg,edge=(PRESSED if active else PRIMARY),SURFACE,""
            if self.disabled:
                bg,fg=SUBTLE,MUTED
        elif self.kind=="tab":
            bg,fg,edge=(SURFACE,PRIMARY,BORDER) if self.selected else (self.cget('bg'),MUTED,"")
        elif self.kind=="link":
            bg,fg,edge=self.cget('bg'),MUTED,""
        if active and self.kind!="primary":
            bg,fg=HOVER,PRIMARY
        if self.disabled and self.kind!="primary":
            fg=MUTED
        if self.tk.call("focus")==str(self):
            edge=MUTED
        rounded(self,1,1,w-1,h-1,14 if self.kind=="primary" else 10,bg,edge)
        arrow=self.kind=="select"
        self.create_text((w-px(20)*arrow)/2,h/2, text=self.text, fill=fg,
                         font=(FONT,-px(15),"bold" if self.selected or self.kind=="primary" else "normal"))
        if arrow:
            self.create_line(w-px(25),h/2-2,w-px(20),h/2+3,w-px(15),h/2-2,fill=fg,width=1.5)


def dropdown(parent,variable,values,width,prefix=""):
    def popup():
        try:
            menu.tk_popup(b.winfo_rootx(),b.winfo_rooty()+b.h)
        finally:
            menu.grab_release()
    b=Button(parent,prefix+variable.get(),popup,width,"select")
    menu=tk.Menu(b,tearoff=False,font=(FONT,-px(15)))
    for v in values:
        menu.add_radiobutton(label=prefix+v,value=v,variable=variable,
                             command=lambda:b.config(text=prefix+variable.get()))
    return b


def illustration(c):
    # A drawing sheet, isometric part and a direction arrow.
    rounded(c,34,9,112,82,10,SUBTLE)
    rounded(c,24,16,104,87,9,SURFACE,DIM)
    c.create_line(34,26,52,26,fill=DIM,width=2)
    c.create_line(34,31,44,31,fill=DIM,width=2)
    for pts,col in [([45,44,64,34,83,44,64,54],SUBTLE),
                    ([45,44,64,54,64,75,45,65],DIM),
                    ([64,54,83,44,83,65,64,75],MUTED)]:
        c.create_polygon(pts,fill=col,outline=PRIMARY,width=1.6)
    c.create_oval(58,41,70,47,outline=PRIMARY,fill=SURFACE,width=1.5)
    c.create_line(36,44,36,64,fill=MUTED,arrow="both",arrowshape=(4,5,2))
    c.create_oval(84,57,118,91,fill=PRIMARY,outline=SURFACE,width=3)
    c.create_line(101,81,101,67,fill=SURFACE,width=2,arrow="last",arrowshape=(6,8,4))


def check_environment(dc, root):
    """Check local files only. A real conversion still needs a working license."""
    try:
        engine = dc.find_engine()
    except RuntimeError as exc:
        if not messagebox.askyesno("未找到 AutoCAD", str(exc).split("。")[0] +
            "。\n\n已安装 AutoCAD？可以手动选择安装文件夹里的 accoreconsole.exe。"
            "\n只选择可信的 AutoCAD 安装文件。本次选择仅在当前窗口有效。\n\n现在选择吗？", parent=root):
            return
        choice = filedialog.askopenfilename(parent=root, title="选择 AutoCAD 安装目录里的 accoreconsole.exe",
                                            filetypes=[("程序文件", "*.exe")])
        if not choice:
            return
        engine = Path(choice)
        if not engine.is_absolute() or engine.name.lower()!=dc.ENGINE or not engine.is_file():
            messagebox.showerror("选错了文件", "请选择 accoreconsole.exe。", parent=root)
            return
        os.environ["DWG_COMPAT_CORE"] = str(engine)
    lines = ["已找到 AutoCAD 后台程序", str(engine)]
    issues = []
    try:
        dc.lisp()
        lines.append("DWG 标注处理文件完整。")
    except (RuntimeError, OSError):
        issues.append("标注处理文件缺失或损坏，请重新完整解压下载包。")
    try:
        from ezexb import raw, ParseOptions
        import exb_reader
        cn, sym = exb_reader.system_fonts()
        lines.append("EXB 读取组件已加载。")
        if not cn:
            issues.append("转换 EXB 需要仿宋、宋体或微软雅黑。请在 Windows 中安装其中一种。")
        if not sym:
            issues.append("缺少 Segoe UI Symbol，部分含特殊符号的 EXB 无法转换。")
        if cn and sym:
            lines.append("已找到 EXB 所需的中文字体和符号字体。")
    except (ImportError,OSError):
        issues.append("无法加载 EXB 组件。请重新完整解压。DWG 和 DXF 仍可单独使用。")
    lines.extend(issues)
    lines.append("\n本次只检查文件。首次使用时，请先打开一次 AutoCAD 确认授权，再用一张图试转。")
    notify = messagebox.showwarning if issues else messagebox.showinfo
    notify("检查运行环境","\n".join(lines),parent=root)


def enable_native_dpi():
    """Opt in before Tk creates its first HWND so Windows won't stretch text."""
    try:
        if ct.windll.user32.SetProcessDpiAwarenessContext(ct.c_void_p(-4)):
            return
        ct.windll.user32.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
    except AttributeError:
        ct.windll.user32.SetProcessDPIAware()


SCALE = 1.0


def px(value):
    return round(value * SCALE)


def launch(dc, args):
    global SCALE
    enable_native_dpi()
    root = tk.Tk()
    try:
        dpi = ct.windll.user32.GetDpiForWindow(wt.HWND(root.winfo_id()))
    except AttributeError:
        dpi = root.winfo_fpixels("1i")
    SCALE = min(max(1, (dpi or 96)/96), root.winfo_screenwidth()/880,
                (root.winfo_screenheight()-80)/590)
    root.tk.call('tk','scaling',SCALE*96/72)
    root.title(dc.NAME)
    icon=tk.PhotoImage(width=32,height=32)
    for y in range(32):
        for x in range(32):
            if max(0,abs(x-15.5)-9)**2+max(0,abs(y-15.5)-9)**2<43:
                dx=abs(x-15.5)
                stroke=dx<11 and (abs(abs(y-11)-5+dx/2)<1.2 or
                                  any(abs(y-k+dx/2)<1.2 for k in (21,26)))
                icon.put(SURFACE if stroke else PRIMARY,(x,y))
    root.iconphoto(True,icon)
    root.configure(bg=BG)
    root.option_add("*Font", (FONT,-px(15)))
    root.minsize(px(858),px(580))
    root.geometry(f"{px(950)}x{min(px(708),root.winfo_screenheight()-px(74))}")
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure("Vertical.TScrollbar",troughcolor=SURFACE,background=BORDER,
                    arrowcolor=MUTED,bordercolor=SURFACE,lightcolor=SURFACE,darkcolor=SURFACE)
    style.map("Treeview.Heading",background=[("active",HOVER)])
    style.configure("Treeview",rowheight=px(40),font=(FONT,-px(15)),foreground=INK,background=SURFACE,
                    fieldbackground=SURFACE,borderwidth=0,relief="flat")
    style.layout("Treeview",[("Treeview.treearea",{"sticky":"nswe"})])
    style.configure("Treeview.Heading",font=(FONT,-px(14)),background=SUBTLE,foreground=MUTED,
                    relief="flat",padding=px(8),borderwidth=0)
    style.map("Treeview",background=[("selected",HOVER)],foreground=[("selected",PRIMARY)])
    style.configure("TProgressbar",troughcolor=BORDER,background=PRIMARY,borderwidth=0,thickness=4)
    mode,weights=tk.StringVar(value=args.mode),tk.StringVar(value=WEIGHTS[args.lineweights])
    version=tk.StringVar(value=args.format)
    note,status=tk.StringVar(),tk.StringVar(value="等待添加图纸")
    queue=SimpleQueue()
    paths,results,details={},{},{}
    busy=False
    stopping=threading.Event()

    def row(parent,bg=BG,**kw):
        widget=tk.Frame(parent,bg=bg)
        widget.pack(fill="x",**kw)
        return widget

    def label(parent,title="",size=15,color=INK,bold=False,**kw):
        return tk.Label(parent,text=title,bg=parent.cget("bg"),fg=color,padx=0,pady=0,
                        font=(FONT,-px(size),"bold" if bold else "normal"),**kw)

    header=row(root,SURFACE)
    logo=tk.Canvas(header,width=px(40),height=px(40),bg=SURFACE,highlightthickness=0)
    logo.pack(side="left",padx=(26,12),pady=16)
    rounded(logo,0,0,40,40,11,PRIMARY)
    for y in (24,19,14):
        logo.create_polygon(8,y,20,y-6,32,y,20,y+6,fill=PRIMARY,outline=SURFACE,width=1.6)
    logo.scale("all",0,0,SCALE,SCALE)
    label(header,dc.NAME,20,INK,True).pack(side="left")
    checkbtn=Button(header,"检查运行环境",lambda:check_environment(dc,root),132)
    checkbtn.pack(side="right",padx=(10,24))
    label(header,"本机处理   ·   v"+dc.VERSION,13,MUTED).pack(side="right",padx=8)
    tk.Frame(root,height=1,bg=BORDER).pack(fill="x")
    body=tk.Frame(root,bg=BG)
    body.pack(fill="both",expand=True,padx=26,pady=(20,20))
    modes=row(body)
    seg=tk.Frame(modes,bg=BORDER)
    seg.pack(side="left")
    tabs={}
    for key,(title,_) in MODES.items():
        tabs[key]=Button(seg,title,lambda k=key:select_mode(k),[100,161,148][len(tabs)],"tab",38)
        tabs[key].pack(side="left",padx=2,pady=3)
    weight=dropdown(modes,weights,WEIGHTS.values(),158)
    weight.pack(side="right")
    fmt=dropdown(modes,version,dc.FORMATS,128,"DWG  ")
    fmt.pack(side="right",padx=(10,10))
    label(modes,"保存为",14,MUTED).pack(side="right")
    label(body,textvariable=note,color=MUTED,size=15,justify="left").pack(anchor="w",pady=(px(12),px(17)))

    footer=row(body,side="bottom",pady=(17,0))
    label(footer,"新图保存在原文件夹里，文件名加上“_兼容”。原图不会被覆盖。",13,MUTED).pack(side="left")
    go=Button(footer,"开始转换",lambda:start(),158,"primary",44)
    go.pack(side="right")
    openbtn=Button(footer,"打开文件夹",lambda:show_folder(),132,"plain",44)
    openbtn.pack(side="right",padx=10)

    canvas=tk.Canvas(body,bg=BG,highlightthickness=0,bd=0)
    canvas.pack(fill="both",expand=True)
    content=tk.Frame(canvas,bg=SURFACE)
    card=canvas.create_window(2,2,window=content,anchor="nw")
    def resize(e):
        canvas.delete("edge")
        outline=rounded(canvas,1,1,e.width-1,e.height-1,14,SURFACE,BORDER)
        canvas.addtag_withtag("edge",outline)
        canvas.tag_lower(outline)
        canvas.coords(card,7,7)
        canvas.itemconfigure(card,width=e.width-14,height=e.height-14)
    canvas.bind("<Configure>",resize)
    empty=tk.Frame(content,bg=SURFACE)
    center=tk.Frame(empty,bg=SURFACE)
    center.place(relx=.5,rely=.49,anchor="center")
    art=tk.Canvas(center,width=px(140),height=px(99),highlightthickness=0,bg=SURFACE)
    art.pack()
    illustration(art)
    art.scale("all",0,0,SCALE,SCALE)
    hint=label(center,"把图纸拖到这里",20,INK,True)
    hint.pack(pady=(10,6))
    label(center,"也可以点击下方按钮选择多张图纸，再点“开始转换”。",14,MUTED).pack()
    Button(center,"选择图纸…",lambda:choose(),144,"primary",42).pack(pady=(20,0))
    for widget in (empty,art,hint):
        widget.config(cursor="hand2")
        widget.bind("<Button-1>",lambda e:choose())

    filled=tk.Frame(content,bg=SURFACE)
    controls=row(filled,SURFACE,pady=(4,8),padx=12)
    label(controls,textvariable=status,size=15,bold=True).pack(side="left")
    addbtn=Button(controls,"继续添加…",lambda:choose(),110)
    addbtn.pack(side="right")
    clearbtn=Button(controls,"清空列表",lambda:remove(True),88,"link")
    clearbtn.pack(side="right",padx=6)
    removebtn=Button(controls,"移除选中",lambda:remove(False),86,"link")
    removebtn.pack(side="right")
    box=tk.Frame(filled,bg=SURFACE)
    box.pack(fill="both",expand=True,padx=10)
    tree=ttk.Treeview(box,columns=("name","action","status"),show="headings",height=4)
    for key,title,width in [("name","文件名",300),("action","处理方式",187),("status","处理进度",290)]:
        tree.heading(key,text=title,anchor="w")
        tree.column(key,width=px(width),minwidth=px(100),stretch=key=="name")
    tree.tag_configure("error",foreground=BAD)
    tree.tag_configure("ok",foreground=OK)
    tree.tag_configure("warn",foreground=WARN)
    def scrolling(parent,widget):
        sc=ttk.Scrollbar(parent,command=widget.yview)
        def update(a,b):
            if float(a)<=0 and float(b)>=1:
                sc.pack_forget()
            elif not sc.winfo_manager():
                sc.pack(side="right",fill="y",before=widget)
            sc.set(a,b)
        widget.configure(yscrollcommand=update)
        widget.pack(fill="both",expand=True)
    scrolling(box,tree)
    bar=ttk.Progressbar(filled,mode="determinate")
    panel=row(filled,SUBTLE,pady=6,padx=10)
    detail=tk.Text(panel,height=6,wrap="char",relief="flat",fg=INK,bg=panel.cget("bg"),
                   padx=12,pady=8,width=60,font=(FONT,-px(14)),spacing3=2)
    scrolling(panel,detail)
    widgets=[*tabs.values(),checkbtn,addbtn,clearbtn,removebtn]

    def layout():
        hidden,visible=(empty,filled) if paths else (filled,empty)
        hidden.pack_forget()
        visible.pack(fill="both",expand=True)
        if paths:
            openbtn.pack(side="right",padx=10)
        else:
            openbtn.pack_forget()

    def select_mode(key):
        mode.set(key)
        note.set(MODES[key][1])
        for k,tab in tabs.items():
            tab.config(selected=k==key)
        weight.config(state="disabled" if key=="quick" else "readonly")
        for i,p in paths.items():
            if i not in results:
                tree.set(i,"action",action(p))
        show()

    def action(p):
        if mode.get()=="compat" and p.suffix.lower()!=".dwg":
            return "请选自动处理"
        if p.suffix.lower()==".dwg" and mode.get()!="quick":
            return "修复 DWG 标注"
        return "更改 DWG 版本" if p.suffix.lower()==".dwg" else p.suffix[1:].upper()+" 转 DWG"

    def describe(p):
        target=p.stem+dc.SUFFIX+".dwg"
        if action(p)=="请选自动处理":
            return "这个模式只处理 DWG 文件。请在上方选择“自动处理”，再开始转换。"
        lines=[f"将保存为 {target}（DWG {version.get()}）"]
        if p.suffix.lower()==".exb":
            lines.append("仅支持部分二维 CAXA 图纸。转换后请对照原图检查尺寸、公差和比例。")
        elif action(p)=="修复 DWG 标注":
            lines.append("能确认连接位置的公差引线会自动接回。需要修改尺寸时，请使用原图。")
            if weights.get()==WEIGHTS["auto"]:
                lines.append("识别出 SolidWorks 图纸后，轮廓线用 0.35 mm，细线和标注用 0.18 mm。")
            else:
                lines.append("保留原图的线宽。")
        lines.append(f"原图所在文件夹  {p.parent}")
        return "\n".join(lines)

    def show(event=None):
        i=next(iter(tree.selection()),None)
        openbtn.config(state="normal" if i in results else "disabled")
        msg=("双击程序后添加图纸，或把原图直接拖到程序图标上立即转换。\n"
             "默认将匹配的 SW 轮廓设为 0.35 mm，细线和标注设为 0.18 mm。\n"
             "EXB 仅支持部分二维模型。转换后请核对尺寸、公差和比例。")
        if i in paths:
            msg=details.get(i, describe(paths[i]))
        detail.config(state="normal")
        detail.delete("1.0","end")
        detail.insert("1.0",msg)
        detail.config(state="disabled")

    def choose():
        add(filedialog.askopenfilenames(parent=root,title="选择原图，可多选",
            filetypes=[("支持的图纸","*.dwg *.exb *.dxf"),("DWG","*.dwg"),("EXB","*.exb"),("DXF","*.dxf")]))

    def add(files):
        if busy or not files:
            return
        last=None
        skipped=0
        known=set(paths.values())
        for file in files:
            p=Path(file).absolute()
            if not p.is_file() or p.suffix.lower() not in (".dwg",".dxf",".exb") or p in known:
                skipped+=1
                continue
            last=tree.insert("","end",values=(p.name,action(p),"等待转换"))
            paths[last]=p
            known.add(p)
        layout()
        if not paths and skipped:
            hint.config(text="请拖入 DWG、EXB 或 DXF 图纸")
        if last:
            hint.config(text="把图纸拖到这里")
            tree.selection_set(last)
            tree.see(last)
        status.set(f"共 {len(paths)} 张图纸" + (f"，忽略 {skipped} 个重复或不支持的文件" if skipped else ""))
        go.config(text="开始转换",state="normal" if paths.keys()-results.keys() else "disabled")

    def remove(all_rows):
        for i in list(paths) if all_rows else tree.selection():
            tree.delete(i)
            for d in (paths,results,details):
                d.pop(i,None)
        layout()
        status.set(f"共 {len(paths)} 张图纸")
        go.config(text="开始转换",state="normal" if paths.keys()-results.keys() else "disabled")
        show()

    def show_folder():
        i=next(iter(tree.selection()),None)
        if i in results:
            try:
                os.startfile(str(Path(results[i]["file"]).parent))
            except OSError as exc:
                messagebox.showerror("无法打开目录",str(exc),parent=root)

    def work(options, pending):
        try:
            engine,code=dc.find_engine(),dc.lisp()
            for idx,(i,path) in enumerate(pending,1):
                if stopping.is_set():
                    break
                queue.put(("begin",i,f"正在处理  {idx} / {len(pending)}"))
                try:
                    output=dc.process_file(options,path,engine,code,lambda s: queue.put(("step",i,s)))
                    queue.put(("ok",i,output))
                except Exception as exc:
                    reason = str(exc) or type(exc).__name__
                    if isinstance(exc, PermissionError):
                        reason = "没有权限读取图纸或保存副本。请先将原图复制到可以写入的本地文件夹。"
                    elif isinstance(exc, FileNotFoundError):
                        reason = "没有找到图纸或所需文件。请确认原图已下载到电脑，并检查运行环境。"
                    queue.put(("error",i,reason))
        except Exception as exc:
            reason = str(exc)
            if "检查运行环境" not in reason:
                reason += "\n请点击窗口右上角的“检查运行环境”。"
            for i,_ in pending:
                queue.put(("error",i,reason))
        finally:
            queue.put(("end",None,None))

    def poll():
        nonlocal busy
        while not queue.empty():
            kind,i,data=queue.get()
            if kind=="end":
                busy=False
                bar.stop()
                bar.pack_forget()
                bar.config(mode="determinate",value=0)
                for w in widgets:
                    w.config(state="normal")
                fmt.config(state="readonly")
                select_mode(mode.get())
                unresolved=len(paths)-len(results)
                go.config(text="继续转换" if unresolved else "已完成",state="normal" if unresolved else "disabled")
                status.set(f"已保存 {len(results)} 张，未完成 {unresolved} 张")
                show()
                return
            if kind=="begin":
                status.set(data)
                tree.selection_set(i)
                tree.see(i)
                tree.item(i,tags=())
                details.pop(i,None)
            elif kind=="step":
                tree.set(i,"status",data)
                details[i]=data
            elif kind=="error":
                tree.item(i,tags=("error",))
                tree.set(i,"status","未保存，原因见下方")
                details[i]=data
            elif kind=="ok":
                results[i]=data
                warn=bool(data["warnings"])
                tree.item(i,tags=("warn" if warn else "ok",))
                tree.set(i,"status",result_status(data))
                details[i]=dc.summary(data)
            if i in tree.selection():
                show()
        root.after(110,poll)

    def start():
        nonlocal busy
        if busy:
            stopping.set()
            go.config(text="正在完成当前图纸",state="disabled")
            return
        pending=[(i,p) for i,p in paths.items() if i not in results]
        if not pending:
            return
        busy=True
        stopping.clear()
        options=Namespace(mode=mode.get(),format=version.get(),sw_project=None,
                          lineweights=next(k for k,v in WEIGHTS.items() if v==weights.get()))
        for w in [*widgets,fmt,weight]:
            w.config(state="disabled")
        go.config(text="此张完成后停止")
        bar.config(mode="indeterminate")
        bar.pack(fill="x",before=panel,padx=12)
        bar.start(14)
        threading.Thread(target=work,args=(options,pending)).start()
        root.after(110,poll)

    def close():
        if not busy:
            root.destroy()
        elif messagebox.askyesno("正在转换","完成当前文件后停止批量任务？",parent=root):
            stopping.set()
            go.config(text="等待当前完成",state="disabled")

    tree.bind("<<TreeviewSelect>>",show)
    tree.bind("<Double-1>",lambda e: show_folder())
    root.protocol("WM_DELETE_WINDOW",close)
    for var in (version,weights):
        var.trace_add("write", lambda *_: show())
    layout()
    select_mode(mode.get())
    show()
    go.config(state="disabled")
    root.update_idletasks()
    if DARK:
        dark = ct.c_int(1)
        ct.windll.dwmapi.DwmSetWindowAttribute(wt.HWND(int(root.frame(),0)),20,ct.byref(dark),4)
    if not accept_drop(root,add):
        hint.config(text="请点击下方按钮选择图纸")
    if args.files:
        add(args.files)
        root.after(180,start)
    root.mainloop()

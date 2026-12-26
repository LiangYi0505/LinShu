"""Small opt-in checklist shared by model and drawing setup. Main thread only."""
import tkinter as tk

from ink import CJK, font
from themes import palette as P
import recognize as r


def amount(n):
    return f'{n/1024:.1f} KB' if 0<n<1024**2 else r.human(n)


def choose(parent, title, heading, body, options, required_bytes, action, *, checked=()):
    """options: (id, label, detail, download bytes). No actions until explicitly accepted."""
    win = tk.Toplevel(parent)
    win.withdraw()
    win.transient(parent)
    win.title(title)
    win.configure(bg=P.PANEL, padx=22, pady=18)
    win.resizable(False, False)
    result = None
    fields = {}
    summary = tk.StringVar(win)
    host=tk.Frame(win,bg=P.PANEL)
    host.pack(fill='both',expand=True)
    canvas=tk.Canvas(host,borderwidth=0,highlightthickness=0,bg=P.PANEL)
    canvas.pack(side='left',fill='both',expand=True)
    content=tk.Frame(canvas,bg=P.PANEL)
    embedded=canvas.create_window(0,0,window=content,anchor='nw')
    def label(text, size, strong=False, color=None):
        tk.Label(content, text=text, font=font(CJK,size,strong), wraplength=494, justify='left',
                 bg=P.PANEL, fg=color or P.MAIN, anchor='w').pack(fill='x', pady=(0,8))
    def selected():
        return tuple(k for k,v in fields.items() if v.get())
    def update(changed=None):
        if 'kb' in fields and 'rank' in fields:
            if changed=='rank' and fields['rank'].get():fields['kb'].set(True)
            if not fields['kb'].get():fields['rank'].set(False)
        total = required_bytes + sum(size for k,_,_,size in options if fields[k].get())
        summary.set('预计下载  '+amount(total)+'   ·   已选 '+str(len(selected()))+' 项配套')
    def accept():
        nonlocal result
        result = selected()
        win.destroy()
    label(heading, 18, True)
    label(body, 13, color=P.SUB)
    # Keep the action visible on short screens and long external workflow lists.
    for key, name, info, size in options:
        var = fields[key] = tk.BooleanVar(win, key in checked)
        pane = tk.Frame(content, bg=P.FIELD, padx=9, pady=6)
        pane.pack(fill='x', pady=3)
        cb = tk.Checkbutton(pane,variable=var,text=name,anchor='w',bg=P.FIELD,fg=P.MAIN,
                            command=lambda k=key:update(k),activeforeground=P.ACCENT,activebackground=P.TINT,
                            selectcolor=P.PANEL,highlightthickness=0,font=font(CJK,14,True))
        cb.pack(fill='x')
        tk.Label(pane,text=info+'  ·  '+(amount(size) if size else '无需下载'),
                 justify='left',wraplength=450,font=font(CJK,12,False),
                 bg=P.FIELD, fg=P.SUB,anchor='w').pack(fill='x',padx=(22,0))
    update()
    tk.Label(win,textvariable=summary,anchor='w',font=font(CJK,14,True),bg=P.PANEL,
             fg=P.ACCENT).pack(fill='x',pady=(14,12))
    footer = tk.Frame(win,bg=P.PANEL)
    footer.pack(fill='x')
    for text,fn,bg,fg in [(action,accept,P.ACCENT,P.INK), ('取消',win.destroy,P.FIELD,P.SUB)]:
        tk.Button(footer,text=text,command=fn,bd=0,padx=18,pady=8,bg=bg,fg=fg,
                  font=font(CJK,14,True)).pack(side='right',padx=(8,0))
    win.bind('<Escape>',lambda _:win.destroy())
    win.update_idletasks()
    height=content.winfo_reqheight()
    width=max(498,content.winfo_reqwidth())
    limit=max(180,win.winfo_screenheight()-win.winfo_reqheight()+canvas.winfo_reqheight()-92)
    canvas.configure(width=width,height=min(height,limit),scrollregion=(0,0,width,height))
    canvas.itemconfigure(embedded,width=width)
    if height>limit:
        bar=tk.Scrollbar(host,command=canvas.yview)
        bar.pack(side='right',fill='y')
        canvas.configure(yscrollcommand=bar.set)
        win.bind('<MouseWheel>',lambda e:canvas.yview_scroll(-1 if e.delta>0 else 1,'units'))
    win.update_idletasks()
    x=parent.winfo_rootx()+(parent.winfo_width()-win.winfo_reqwidth())//2
    y=parent.winfo_rooty()+(parent.winfo_height()-win.winfo_reqheight())//2
    x=min(x,win.winfo_screenwidth()-win.winfo_reqwidth()-16)
    y=min(y,win.winfo_screenheight()-win.winfo_reqheight()-65)
    win.geometry(f'+{max(0,x)}+{max(0,y)}')
    win.deiconify()
    win.grab_set()
    win.wait_window()
    return result

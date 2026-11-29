"""Small local launcher for provider-neutral episode handoffs and production."""
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import ttk
import webbrowser
import top5_engine as engine

from workspace import ROOT

class Studio(tk.Tk):
    def __init__(self):
        super().__init__();self.title('GTA 6 Top 5 Studio — reusable workflow');self.geometry('1120x770');self.minsize(950,650)
        self.events=queue.Queue();self.busy=False;engine.runtime_environment();engine.migrate()
        ttk.Label(self,text='GTA 6 / TOP 5 STUDIO',font=('Segoe UI',22,'bold')).pack(anchor='w',padx=22,pady=(20,4))
        ttk.Label(self,text='Saved episodes · changing themes · five distinct moments · original audio · any capable AI agent').pack(anchor='w',padx=22)
        row=ttk.Frame(self);row.pack(fill='x',padx=22,pady=15)
        ttk.Label(row,text='Theme:').pack(side='left');self.theme=tk.StringVar(value='auto')
        ids=['auto']+[t['id'] for t in engine.read(engine.CONFIG)['themes']]
        ttk.Combobox(row,textvariable=self.theme,values=ids,state='readonly',width=20).pack(side='left',padx=8)
        ttk.Button(row,text='Prepare / resume episode',command=self.prepare).pack(side='left',padx=5)
        ttk.Button(row,text='New extra episode',command=lambda:self.prepare(True)).pack(side='left',padx=5)
        ttk.Button(row,text='Copy AI handoff',command=self.copy_handoff).pack(side='left',padx=5)
        ttk.Button(row,text='Diagnostics',command=lambda:self.run(['doctor'])).pack(side='left',padx=5)
        self.jobs=ttk.Treeview(self,columns=('theme','status','detail'),show='headings',height=8)
        for key,text,width in [('theme','EPISODE / THEME',300),('status','STATE',150),('detail','NEXT STEP',570)]:self.jobs.heading(key,text=text);self.jobs.column(key,width=width)
        self.jobs.pack(fill='x',padx=22);self.jobs.bind('<<TreeviewSelect>>',lambda e:self.show())
        row=ttk.Frame(self);row.pack(fill='x',padx=22,pady=12)
        for label,callback in [('Research sources',self.research),('Build selected',self.build),('Hyperframes',self.preview),('Video',self.video),('Pool status',self.pool_status),('Dashboard',self.dashboard),('Episode folder',self.open_folder),('Instructions',lambda:os.startfile(ROOT/'top5'/'README.txt'))]:ttk.Button(row,text=label,command=callback).pack(side='left',padx=(0,7))
        self.status=ttk.Label(self,text='Prepare an episode, then copy its self-contained handoff into your AI agent.');self.status.pack(anchor='w',padx=22)
        self.console=tk.Text(self,font=('Consolas',10),wrap='word',height=20);self.console.pack(fill='both',expand=True,padx=22,pady=(10,20))
        self.refresh();self.show();self.after(200,self.poll)

    def selected(self):
        selected=self.jobs.selection();return engine.folder(selected[0]) if selected else None

    def refresh(self,select=None):
        prior=select or (self.jobs.selection()[0] if self.jobs.selection() else None)
        self.jobs.delete(*self.jobs.get_children())
        for p in reversed(engine.entries()):
            d=engine.read(p/'episode.json');s=engine.read(p/'state.json');self.jobs.insert('','end',iid=d['id'],values=(d['theme']+' / '+d['id'],s['status'],s['detail']))
        if prior and self.jobs.exists(prior):self.jobs.selection_set(prior)
        elif self.jobs.get_children():self.jobs.selection_set(self.jobs.get_children()[0])

    def show(self):
        self.console.delete('1.0','end');self.console.insert('end',engine.brief_text(self.selected()))

    def prepare(self,extra=False):
        if self.busy:return
        try:
            p=engine.new(None if self.theme.get()=='auto' else self.theme.get(),extra);self.refresh(p.name);self.show();self.status.configure(text='Episode prepared. Copy AI handoff; your agent resumes from the saved state.')
        except Exception as exc:self.status.configure(text=str(exc))

    def copy_handoff(self):
        p=self.selected()
        if not p:self.prepare();p=self.selected()
        if not p:return
        engine.handoff(p);self.clipboard_clear();self.clipboard_append((p/'handoff.txt').read_text(encoding='utf-8'));self.status.configure(text='Copied: current episode state and complete provider-neutral AI instructions.')

    def run(self,args):
        if self.busy:return
        self.busy=True;self.status.configure(text='Running locally; logs and episode state are saved.')
        def worker():
            try:
                python=ROOT/'.venv/Scripts/python.exe';env=dict(os.environ,PYTHONIOENCODING='utf-8')
                proc=subprocess.Popen([str(python),'-u',str(ROOT/'top5.py'),*args],cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
                for line in proc.stdout:self.events.put(('log',line))
                self.events.put(('done',proc.wait()))
            except Exception as exc:self.events.put(('log',str(exc)+'\n'));self.events.put(('done',1))
        threading.Thread(target=worker,daemon=True).start()

    def poll(self):
        try:
            while True:
                kind,value=self.events.get_nowait()
                if kind=='log':
                    self.console.insert('end',value);self.console.see('end')
                    # The CLI also persists build output in the selected episode.
                    if 'http://localhost:' in value:
                        import re
                        match=re.search(r'http://localhost:[0-9]+[^\s"\\]*',value)
                        if match:webbrowser.open(match[0])
                else:self.busy=False;self.refresh();self.status.configure(text='Finished. Read the saved episode state.' if value==0 else 'Needs attention. The actual error is in the log.')
        except queue.Empty:pass
        self.after(250,self.poll)

    def build(self):
        p=self.selected()
        if p:self.run(['build',p.name])
    def research(self):
        p=self.selected()
        if not p:self.prepare();p=self.selected()
        if p:self.run(['research',p.name])
    def preview(self):
        p=self.selected()
        if p and (p/'project/index.html').exists():self.run(['preview',p.name])
        else:self.status.configure(text='The agent must select and build five moments first.')
    def video(self):
        p=self.selected()
        if p and (p/'project/short.mp4').exists():os.startfile(p/'project/short.mp4')
    def pool_status(self):
        pools=[p for p in (ROOT/'outputs'/'pool').glob('*/pool.json') if p.is_file()]
        if not pools:self.status.configure(text='No shared candidate pool exists yet; create one with top5.py pool new.')
        else:self.run(['pool','status',max(pools,key=lambda p:p.stat().st_mtime).parent.name])
    def dashboard(self):
        import dashboard
        try:
            result=dashboard.write()
            self.status.configure(text=f"Dashboard refreshed: {result['episodes']} episodes, {result['pools']} pools, {result['failures']} logged failures.")
            webbrowser.open(Path(result['html']).resolve().as_uri())
        except Exception as exc:self.status.configure(text=str(exc))
    def open_folder(self):
        p=self.selected()
        if p:os.startfile(p)
if __name__=='__main__':
    app=Studio()
    if '--smoke-test' in sys.argv:
        app.withdraw();app.update_idletasks();print('Top 5 launcher initialized; episodes:',len(app.jobs.get_children()));app.destroy()
    else:app.mainloop()

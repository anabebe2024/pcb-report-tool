"""Native chooser, launched only after an explicit user click."""
import sys
import os
from pathlib import Path
from simulation_io import atomic_json


def browse_designs(path):
    path=Path(path)
    if not path.is_absolute() or path.drive.upper() not in ('D:','E:'):raise ValueError('请选择D/E盘目录')
    if not path.is_dir():raise ValueError('目录不存在')
    if path.is_symlink() or path.is_junction():raise ValueError('不能浏览链接目录')
    path=path.resolve()
    if path.drive.upper() not in ('D:','E:'):raise ValueError('目录必须位于D/E盘')
    rows=[]
    for child in path.iterdir():
        if child.is_symlink() or child.is_junction():continue
        folder=child.is_dir()
        if folder or child.name.lower().endswith(('.zip','.tgz','.tar.gz')):
            rows.append(dict(name=child.name,path=str(child),directory=folder))
    return dict(path=str(path),parent=str(path.parent) if path.parent!=path else None,
                entries=sorted(rows,key=lambda r:(not r['directory'],r['name'].casefold())))


def design_candidates(path):
    path=Path(path)
    if not path.is_absolute() or path.drive.upper() not in ('D:','E:'):
        raise ValueError('请选择D/E盘的文件或文件夹')
    if not path.exists():raise ValueError('所选路径不存在')
    if path.is_symlink() or path.is_junction():raise ValueError('设计输入不能是链接')
    if path.is_file():
        if not path.name.lower().endswith(('.zip','.tgz','.tar.gz')):raise ValueError('请选择ZIP、TGZ或TAR.GZ设计包')
        return [str(path.resolve())]
    found=[]
    def failed(error):raise error
    for folder,dirs,files in os.walk(path,onerror=failed):
        current=Path(folder)
        dirs[:]=[d for d in dirs if not (current/d).is_symlink() and not (current/d).is_junction()]
        if (current/'matrix/matrix').is_file() and (current/'steps').is_dir():
            found.append(str(current.resolve()));dirs.clear();continue
        found.extend(str((current/f).resolve()) for f in files if f.lower().endswith(('.zip','.tgz','.tar.gz')) and not (current/f).is_symlink())
    if not found:raise ValueError('未找到ODB++设计目录或ZIP/TGZ/TAR.GZ文件，请选择包含matrix和steps的目录')
    return sorted(set(found),key=str.casefold)


def main():
    import tkinter as tk
    from tkinter import filedialog
    root=tk.Tk();root.withdraw();root.attributes('-topmost',True);root.update()
    try:
        mode=sys.argv[2] if len(sys.argv)>2 else 'file'
        if mode not in ('file','directory'):raise ValueError('选择方式无效')
        options=dict(parent=root,initialdir='D:/')
        if mode=='directory':path=filedialog.askdirectory(title='选择ODB++设计目录或存放设计的文件夹',mustexist=True,**options)
        else:path=filedialog.askopenfilename(title='选择一个ODB++设计压缩文件',filetypes=[('ODB++','*.zip *.tgz *.tar.gz')],**options)
        if path and Path(path).drive.upper() not in ('D:','E:'):raise ValueError('请选择D盘或E盘文件')
        atomic_json(Path(sys.argv[1]),dict(path=path or None))
    except Exception as exc:
        atomic_json(Path(sys.argv[1]),dict(error='未能打开或完成选择：'+str(exc)))
    finally:root.destroy()


if __name__=='__main__':main()

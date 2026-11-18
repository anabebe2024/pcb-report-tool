"""Window-owned LRU caches; never modify or retain handles to source files."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
import gc,threading
from PIL import Image,ImageTk


def _identity(path):
    path=Path(path);stat=path.stat()
    return str(path.resolve()),stat.st_mtime_ns,stat.st_size


def _source(path,sources,lock,stopped,budget):
    key=_identity(path)
    with lock:
        if stopped.is_set():raise RuntimeError('图片缓存已关闭')
        if key in sources:sources.move_to_end(key);return sources[key][0]
    with Image.open(path) as image:original=image.convert('RGB')
    with lock:
        if stopped.is_set():
            original.close();raise RuntimeError('图片缓存已关闭')
        sources[key]=(original,original.width*original.height*3)
        # Views own references to evicted RGB images, which have no file handles.
        while len(sources)>1 and sum(value[1] for value in sources.values())>budget:sources.popitem(last=False)
    return original


def _prepare_image(path,size,bounds,*,sources,lock,stopped,budget):
    original=_source(path,sources,lock,stopped,budget)
    if size is None:
        ratio=min(1,bounds[0]/original.width,bounds[1]/original.height)
        size=(max(1,round(original.width*ratio)),max(1,round(original.height*ratio)))
    return (_identity(path),tuple(size)),original,original.resize(size,Image.Resampling.BILINEAR)


class ImagePreviewCache:
    def __init__(self,master,budget=64*1024*1024):
        self.master=master;self.budget=budget
        self.sources=OrderedDict();self.photos=OrderedDict()
        self._lock=threading.Lock();self._executor=None;self._requests={};self._retired=[]
        self._poll_job=None;self._closed=False
        self._stopped=threading.Event()
        # Worker arguments contain only PIL/cache state, never the Tk owner or callbacks.
        self._prepare=partial(_prepare_image,sources=self.sources,lock=self._lock,stopped=self._stopped,budget=budget)

    @staticmethod
    def identity(path):
        return _identity(path)

    def _trim(self,cache):
        while len(cache)>1 and sum(value[1] for value in cache.values())>self.budget:
            cache.popitem(last=False)

    def source(self,path):
        return _source(path,self.sources,self._lock,self._stopped,self.budget)

    def cached_photo(self,path,size):
        key=(self.identity(path),tuple(size))
        if key not in self.photos:return None
        self.photos.move_to_end(key);return self.photos[key][0]

    def cached_source(self,path):
        key=self.identity(path)
        with self._lock:
            entry=self.sources.get(key)
            if entry:self.sources.move_to_end(key)
            return entry[0] if entry else None

    @staticmethod
    def _discard(future):
        if not future.cancelled():
            try:future.result()[2].close()
            except Exception:pass  # A superseded/closed request has no consumer for its error.

    def retain_channels(self,channels):
        for channel in list(self._requests):
            if channel not in channels:
                _,future,_,_=self._requests.pop(channel)
                if not future.cancel():self._retired.append(future)

    def request(self,path,ready,*,size=None,bounds=(600,650),error=None,channel='image'):
        """Decode/resize off-thread; callbacks and Tk image creation stay on the UI thread."""
        if self._closed:return
        identity=self.identity(path);spec=(identity,tuple(size) if size else None,tuple(bounds))
        old=self._requests.get(channel)
        if old and old[0]==spec:
            self._requests[channel]=(spec,old[1],ready,error);return
        if old:
            if not old[1].cancel():self._retired.append(old[1])
        if self._executor is None:
            gc.collect()  # Finalize closed Tk variable cycles on the UI thread before starting a worker.
            self._executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='image-preview')
        future=self._executor.submit(self._prepare,path,size,bounds)
        self._requests[channel]=(spec,future,ready,error)
        if self._poll_job is None:self._poll_job=self.master.after(20,self._poll)

    def _poll(self):
        self._poll_job=None
        for future in self._retired[:]:
            if future.done():self._discard(future);self._retired.remove(future)
        for channel,request in list(self._requests.items()):
            if self._closed or self._requests.get(channel) is not request:continue
            _,future,ready,error=request
            if not future.done():continue
            del self._requests[channel]
            try:
                key,original,resized=future.result()
                try:
                    photo=ImageTk.PhotoImage(resized,master=self.master)
                    self.photos[key]=(photo,resized.width*resized.height*4);self._trim(self.photos)
                finally:resized.close()
            except Exception as exc:
                if error:error(exc)
            else:ready(photo,original)
        if not self._closed and self._poll_job is None and (self._requests or self._retired):self._poll_job=self.master.after(20,self._poll)

    def photo(self,path,size):
        key=(self.identity(path),tuple(size))
        if key not in self.photos:
            original=self.source(path)
            resized=original.resize(size,Image.Resampling.BILINEAR)
            try:photo=ImageTk.PhotoImage(resized,master=self.master)
            finally:resized.close()
            self.photos[key]=(photo,size[0]*size[1]*4)
            self._trim(self.photos)
        self.photos.move_to_end(key)
        return self.photos[key][0]

    def thumbnail(self,path,bounds=(600,650)):
        original=self.source(path)
        ratio=min(1,bounds[0]/original.width,bounds[1]/original.height)
        return self.photo(path,(max(1,round(original.width*ratio)),max(1,round(original.height*ratio))))

    def close(self):
        self._closed=True;self._stopped.set()
        if self._poll_job is not None:self.master.after_cancel(self._poll_job);self._poll_job=None
        for _,future,_,_ in self._requests.values():
            if not future.cancel():future.add_done_callback(self._discard)
        for future in self._retired:future.add_done_callback(self._discard)
        self._requests.clear();self._retired.clear()
        if self._executor:self._executor.shutdown(wait=False,cancel_futures=True)
        self.photos.clear()
        with self._lock:self.sources.clear()

"""Rendering caches do not change measurements or reopen unchanged originals."""
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
import threading,time
from unittest.mock import patch
from PIL import Image
from image_preview_cache import ImagePreviewCache


class PreviewCacheTests(unittest.TestCase):
    def setUp(self):
        base=Path(r'E:\AI_TempFile\pcb_preview_cache_tests');base.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=base);self.path=Path(self.temp.name)/'image.png'
        Image.new('RGB',(200,160),'red').save(self.path)
        self.root=tk.Tk();self.root.withdraw();self.cache=ImagePreviewCache(self.root)

    def tearDown(self):
        self.cache.close();self.root.destroy();self.temp.cleanup()

    def test_repeated_thumbnail_decodes_and_uploads_once(self):
        with patch('image_preview_cache.Image.open',wraps=Image.open) as read:
            one=self.cache.thumbnail(self.path);two=self.cache.thumbnail(self.path)
        self.assertIs(one,two);self.assertEqual(read.call_count,1)

    def test_changing_zoom_reuses_decoded_original(self):
        with patch('image_preview_cache.Image.open',wraps=Image.open) as read:
            one=self.cache.photo(self.path,(100,80));self.cache.photo(self.path,(200,160))
            self.assertIs(one,self.cache.photo(self.path,(100,80)))
        self.assertEqual(read.call_count,1)

    def test_replaced_file_invalidates_cache(self):
        one=self.cache.thumbnail(self.path)
        Image.new('RGB',(220,180),'blue').save(self.path)
        two=self.cache.thumbnail(self.path)
        self.assertIsNot(one,two);self.assertEqual(two.width(),220)
        self.assertEqual(self.cache.source(self.path).getpixel((0,0)),(0,0,255))

    def test_budget_eviction_and_cleanup(self):
        self.cache.budget=150000
        self.cache.photo(self.path,(100,80))
        for n in range(4):
            path=self.path.with_name(f'other{n}.png');Image.new('RGB',(200,160),'blue').save(path)
            self.cache.photo(path,(100,80))
        self.assertEqual(len(self.cache.sources),1)
        self.assertLessEqual(sum(v[1] for v in self.cache.photos.values()),self.cache.budget)
        self.cache.close();self.assertFalse(self.cache.sources);self.assertFalse(self.cache.photos)

    def wait_for(self,predicate):
        deadline=time.monotonic()+3
        while not predicate() and time.monotonic()<deadline:self.root.update();time.sleep(.005)
        self.assertTrue(predicate())

    def test_background_decode_keeps_tk_on_main_and_supersedes_old_request(self):
        self.assertNotIn(self.root,self.cache._prepare.keywords.values())
        gate=threading.Event();entered=threading.Event();main=threading.get_ident();prepared=self.cache._prepare;seen=[]
        def slow(*args):
            self.assertNotEqual(threading.get_ident(),main);entered.set();gate.wait(2);return prepared(*args)
        def ready(photo,original):
            self.assertEqual(threading.get_ident(),main);seen.append(photo.width())
        try:
            with patch.object(self.cache,'_prepare',side_effect=slow):
                start=time.monotonic();self.cache.request(self.path,lambda *a:seen.append('stale'),size=(70,56))
                self.assertLess(time.monotonic()-start,.1);self.assertTrue(entered.wait(1))
                self.cache.request(self.path,ready,size=(90,72));gate.set();self.wait_for(lambda:bool(seen))
            self.assertEqual(seen,[90]);self.assertEqual(self.cache.cached_photo(self.path,(90,72)).width(),90)
        finally:gate.set()

    def test_async_error_and_close_do_not_touch_destroyed_window(self):
        bad=self.path.with_name('broken.png');bad.write_bytes(b'not an image');errors=[]
        self.cache.request(bad,lambda *a:self.fail('broken image'),error=lambda e:errors.append(str(e)))
        self.wait_for(lambda:bool(errors))
        gate=threading.Event();entered=threading.Event();prepare=self.cache._prepare
        def slow(*args):entered.set();gate.wait(2);return prepare(*args)
        with patch.object(self.cache,'_prepare',side_effect=slow):
            self.cache.request(self.path,lambda *a:self.fail('closed window'));self.assertTrue(entered.wait(1))
            self.cache.close();gate.set()
        self.assertFalse(self.cache._requests);self.assertIsNone(self.cache._poll_job)

    def test_callback_can_replace_another_ready_channel(self):
        from concurrent.futures import Future
        a=Future();b=Future();seen=[]
        for future in (a,b):future.set_result(((self.cache.identity(self.path),(20,16)),Image.new('RGB',(20,16)),Image.new('RGB',(20,16))))
        spec=('test',)
        def first(*args):self.cache.request(self.path,lambda photo,original:seen.append('new'),size=(30,24),channel='render')
        self.cache._requests={'source':(spec,a,first,None),'render':(spec,b,lambda *args:seen.append('old'),None)}
        self.cache._poll();self.wait_for(lambda:bool(seen));self.assertEqual(seen,['new'])

    def test_leaving_view_cancels_queued_thumbnails(self):
        from concurrent.futures import Future
        future=Future();self.cache._requests={'offscreen':(('spec',),future,lambda *args:None,None)}
        self.cache.retain_channels({'visible'});self.assertTrue(future.cancelled());self.assertFalse(self.cache._requests)


if __name__=='__main__':unittest.main()

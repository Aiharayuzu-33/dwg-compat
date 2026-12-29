"""Offline conversion checks. No CAD, private drawings or ezexb required."""
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dwg_compat as dc
import exb_reader as ex


class QuickTests(unittest.TestCase):
    def test_custom_install_path_and_quoted_override(self):
        import os
        with TemporaryDirectory() as root:
            path = Path(root) / '应用 程序' / dc.ENGINE
            path.parent.mkdir()
            path.touch()
            with patch.dict(os.environ, {'DWG_COMPAT_CORE': f'  "{path}" '}):
                self.assertEqual(dc.find_engine(), path)
            with patch.dict(os.environ, {'DWG_COMPAT_CORE': str(path.parent / 'acad.exe')}):
                with self.assertRaisesRegex(RuntimeError, 'DWG_COMPAT_CORE'):
                    dc.find_engine()

    def test_no_installed_engine(self):
        import os
        with patch.dict(os.environ, {'DWG_COMPAT_CORE': ''}), patch.object(dc, 'engine_paths', return_value=[]):
            with self.assertRaisesRegex(RuntimeError, 'AutoCAD'):
                dc.find_engine()

    def test_optional_fonts(self):
        import os
        with TemporaryDirectory() as root, patch.dict(os.environ, {'WINDIR': root}):
            fonts = Path(root) / 'Fonts'
            fonts.mkdir()
            self.assertEqual(ex.system_fonts(), (None, False))
            (fonts / 'msyh.ttc').touch()
            self.assertEqual(ex.system_fonts(), ('msyh.ttc', False))
            (fonts / 'simfang.ttf').touch()
            (fonts / 'seguisym.ttf').touch()
            self.assertEqual(ex.system_fonts(), ('simfang.ttf', True))

    def test_dispatch(self):
        args = SimpleNamespace(format='2013', mode='auto', lineweights='auto', sw_project=None)
        with patch.object(dc, 'convert', return_value={}) as compat, \
             patch.object(dc, 'warnings_for', return_value=[]), \
             patch.object(dc, 'quick_convert') as quick:
            for name in ['a.EXB','b.Dxf','c.dwg']:
                dc.process_file(args,name,None,None,lambda s:None)
            self.assertEqual(quick.call_count,2)
            self.assertEqual(compat.call_count,1)
            args.mode='quick'
            dc.process_file(args,'c.dwg',None,None,lambda s:None)
            self.assertEqual(quick.call_count,3)

    def test_unsafe_symbol_not_substituted(self):
        from collections import Counter
        w=ex.Writer.__new__(ex.Writer)
        w.info,w.counts,w.handle,w.tokens=Counter(),Counter(),500,[]
        w.styles={1:'fangsong_gb2312',2:'amgdt'}
        w.fonts={'EXB_SYMBOL':'seguisym.ttf'}

        def draw(s,style):
            return w.label(s,(1,2,0),4,5,3,0,style,'0')

        self.assertIn('\nd\n',draw('d',1))
        self.assertEqual(w.review_positions(),[])
        w.tokens.clear()
        draw('d ',1)
        w.label('6 ',(17,2,0),4,5,3,0,1,'0')
        w.label('U ',(25,2,0),4,5,3,0,1,'0')
        self.assertEqual(w.review_positions(),[[1,2]])
        for s in ['%%', '%% ', '标记 %%']:
            result=draw(s,1)
            self.assertEqual(result.count('\nTEXT\n'),2)
            self.assertNotIn('%%',result)
            self.assertEqual(result.count('%'),2)
        for s in ['%%c12','%%d','%%p','%%%','5%']:
            self.assertIn('\n'+s+'\n',draw(s,1))
        self.assertIn('EXB_SYMBOL',draw('∅',1))
        self.assertIn('EXB_CN',draw('x',1))
        self.assertEqual(draw('x',2).count('\nLINE\n'),4)
        with self.assertRaises(ValueError):
            draw('d',2)
        with self.assertRaises(ValueError):
            draw('a\n0\nLINE',1)

    def test_missing_or_changed_geometry(self):
        with TemporaryDirectory() as root:
            a,b=Path(root)/'a.dxf',Path(root)/'b.dxf'
            def diagram(x):
                return ex.tag(2,'ENTITIES',0,'LINE',5,'B0',10,x,20,1,11,9,21,4,0,'ENDSEC')
            a.write_text(diagram(5))
            ex.compare(a,a,{'LINE':1})
            for content in [diagram(6),ex.tag(2,'ENTITIES',0,'ENDSEC'),diagram(5)[:-9]]:
                b.write_text(content)
                with self.assertRaises(ValueError):
                    ex.compare(a,b,{'LINE':1})

    def test_unsupported_geometry(self):
        with self.assertRaises(ValueError):
            ex.Writer.__new__(ex.Writer).geometry({'kind':'Unknown'},'0',18)


if __name__ == '__main__':
    unittest.main()

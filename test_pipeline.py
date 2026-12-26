import unittest
from unittest.mock import patch

import director as d


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.film = dict(画风="写实", 角色与道具="蓝纸船", 种子=1234, 竖屏=False,
                         镜头=[dict(画面="漂浮", 台词="", 音效="风") for _ in range(2)])

    def test_output_override(self):
        with patch.dict(d.os.environ, {'FRAMEPILOT_OUT': 'custom-projects'}):
            self.assertEqual(d.output_root(), d.Path('custom-projects').resolve())

    def test_windows_drive(self):
        with patch.dict(d.os.environ, {'FRAMEPILOT_OUT': ''}), patch.object(d.Path, 'is_dir', return_value=True):
            expected = d.Path('D:/AI/短剧作品') if d.os.name == 'nt' else d.Path.home() / 'Videos' / 'FramePilot'
            self.assertEqual(d.output_root(), expected)

    def test_missing_drive(self):
        with patch.dict(d.os.environ, {'FRAMEPILOT_OUT': ''}), patch.object(d.Path, 'is_dir', return_value=False):
            self.assertEqual(d.output_root(), d.Path.home() / 'Videos' / 'FramePilot')

    def test_portrait(self):
        self.film["竖屏"] = True
        graph = d.spec(self.film, 0)
        shot = graph["5"]["inputs"]
        self.assertEqual((shot["width"], shot["height"], shot["length"]), (480,864,124))
        self.assertEqual(graph["9"]["inputs"]["steps"], 8)

    def test_retake_only_changes_one_shot(self):
        before = [d.spec(self.film,i) for i in range(2)]
        self.film["镜头"][1]["重拍"] = 1
        self.assertEqual(before[0],d.spec(self.film,0))
        self.assertNotEqual(before[1],d.spec(self.film,1))

    @patch("director.api")
    def test_agent_submission(self, api):
        api.side_effect = [{"comfy_online":True},{"ok":True,"prompt_ids":["demo"]}]
        self.assertEqual(d.submit(d.spec(self.film,0),"film",True,check=False),"demo")
        self.assertEqual(api.call_args.args[1]["seed"],1234)

    @patch("director.api")
    def test_reject_offline_agent(self, api):
        api.return_value = {"comfy_online":False}
        with self.assertRaises(RuntimeError):
            d.submit(d.spec(self.film,0),"film",True,check=False)
        self.assertEqual(api.call_count,1)

    @patch("director.api")
    def test_direct(self, api):
        api.return_value = {"prompt_id":"direct"}
        self.assertEqual(d.submit(d.spec(self.film,1),"film",check=False),"direct")
        self.assertEqual(api.call_args.args[0],"prompt")

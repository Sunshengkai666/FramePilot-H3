import unittest

import director as d


class SnapTest(unittest.TestCase):
    def test_snap_to_17n_plus_5(self):
        for want in (124, 243, 294, 362):
            self.assertEqual(d.snap(want), want)

    def test_snap_rounds_and_clamps(self):
        self.assertEqual(d.snap(1), 5)
        self.assertEqual(d.snap(1000), d.SHOT_MAX)
        self.assertEqual((d.snap(120) - 5) % 17, 0)

    def test_seconds(self):
        self.assertAlmostEqual(d.secs(124), 5.17, places=2)


class ReferenceTest(unittest.TestCase):
    def setUp(self):
        self.refs = ["fp/actor_b_1.jpg", "fp/actor_b_2.jpg"]
        self.film = dict(
            画风="写实", 角色与道具="蓝白运动校服", 世界="中国高中教室，同一天下午。", 种子=1234, 竖屏=False,
            角色表={"actor_b": dict(锁="黑框眼镜", 参考=self.refs)},
            镜头=[dict(画面="靠墙玩手指", 台词="", 音效="鸟叫", 人物=["actor_b"]),
                  dict(画面="推门进来", 台词="哟，挺闲啊。", 音效="门轴声", 人物=["actor_b"], 说话人="actor_b")])

    def test_ref_workflow_uses_nested_ref_slots(self):
        g = d.refspec(self.film, 0)
        self.assertEqual(g["5"]["class_type"], "MiniMaxH3ReferenceToVideo")
        self.assertIn("ref_images.ref_image_1", g["5"]["inputs"])
        self.assertIn("ref_images.ref_image_2", g["5"]["inputs"])
        self.assertNotIn("ref_image_1", g["5"]["inputs"])
        self.assertEqual(g["5"]["inputs"]["ref_images.ref_image_1"], ["101", 0])
        self.assertEqual(g["5"]["inputs"]["length"], d.SHOT)
        self.assertEqual(g["5"]["inputs"]["ref_image_size"], "match")

    def test_speaker_and_silence_injected(self):
        g = d.refspec(self.film, 1)
        text = g["5"]["inputs"]["prompt"]
        self.assertIn("由 actor_b 开口说出", text)
        self.assertIn("哟，挺闲啊。", text)

    def test_anchor_relay_chain(self):
        g = d.refspec(self.film, 1, anchor="fp_anchor_1.jpg")
        self.assertEqual(g["17"]["class_type"], "MiniMaxH3AddGuide")
        self.assertEqual(g["17"]["inputs"]["frame_idx"], 0)
        self.assertEqual(g["16"]["inputs"]["image"], "fp_anchor_1.jpg")
        self.assertEqual(g["7"]["inputs"]["conditioning"], ["17", 0])
        # 默认策略仍保留原照参考；只有显式开启「原照只定妆」才停发已出场角色的原照。
        self.assertIn("ref_images.ref_image_1", g["5"]["inputs"])

    def test_photo_only_first_shot_omits_raw_refs_when_anchored(self):
        film = {**self.film, "原照只定妆": True}
        first = d.refspec(film, 0)
        self.assertIn("ref_images.ref_image_1", first["5"]["inputs"])
        self.assertIn("定妆参考照片", first["5"]["inputs"]["prompt"])
        later = d.refspec(film, 1, anchor="fp_anchor_1.jpg")
        self.assertFalse(any(k.startswith("ref_images.") for k in later["5"]["inputs"]))
        self.assertEqual(later["17"]["class_type"], "MiniMaxH3AddGuide")
        self.assertEqual(later["17"]["inputs"]["frame_idx"], 0)
        prompt = later["5"]["inputs"]["prompt"]
        self.assertIn("上一镜的最后一帧", prompt)
        self.assertIn("没有附原照的已出场角色", prompt)
        self.assertIn("黑框眼镜", prompt)
        self.assertNotIn("定妆参考照片", prompt)
        self.assertIn("由 actor_b 开口说出", prompt)

    def test_photo_only_new_cast_still_gets_raw_refs(self):
        film = {**self.film, "原照只定妆": True}
        film["角色表"] = {**film["角色表"], "actor_c": dict(锁="圆脸", 参考=["fp/actor_c_1.jpg"])}
        film["镜头"] = [
            dict(画面="低头看书", 台词="", 音效="鸟叫", 人物=["actor_b"]),
            dict(画面="回头说话", 台词="来了。", 音效="", 人物=["actor_b", "actor_c"], 说话人="actor_b"),
        ]
        g = d.refspec(film, 1, anchor="fp_anchor_1.jpg")
        images = [n["inputs"]["image"] for n in g.values()
                  if n.get("class_type") == "LoadImage"]
        self.assertIn("fp/actor_c_1.jpg", images)
        self.assertNotIn(self.refs[0], images)
        self.assertEqual(g["5"]["inputs"]["ref_images.ref_image_1"], ["101", 0])
        self.assertIn("没有附原照", g["5"]["inputs"]["prompt"])

    def test_voiceover_speaker_is_not_asked_to_show_up(self):
        film = dict(self.film)
        film["镜头"] = [dict(self.film["镜头"][1], 说话人="班主任")]
        g = d.refspec(film, 0)
        prompt = g["5"]["inputs"]["prompt"]
        self.assertIn("画外音", prompt)
        self.assertIn("画面中不要出现 班主任", prompt)
        self.assertNotIn("画面中只有 班主任 的嘴在动", prompt)
        self.assertIn("保持闭嘴", prompt)

    def test_no_anchor_skips_guide(self):
        g = d.refspec(self.film, 0)
        self.assertNotIn("17", g)
        self.assertEqual(g["7"]["inputs"]["conditioning"], ["5", 0])

    def test_shot_graph_falls_back_to_text(self):
        plain = dict(self.film)
        plain.pop("角色表")
        self.assertEqual(d.shot_graph(plain, 0)["5"]["class_type"], "MiniMaxH3ImageToVideo")

    def test_shot_graph_prefers_reference(self):
        self.assertEqual(d.shot_graph(self.film, 0)["5"]["class_type"], "MiniMaxH3ReferenceToVideo")

    def test_retake_isolates_one_shot(self):
        before = [d.refspec(self.film, i) for i in range(2)]
        self.film["镜头"][1]["重拍"] = 1
        self.assertEqual(before[0], d.refspec(self.film, 0))
        self.assertNotEqual(before[1], d.refspec(self.film, 1))


class PrecheckTest(unittest.TestCase):
    """预检必须在不联网的情况下也能工作，所以自己造一份最小节点表。"""

    def setUp(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        tmp = self.enterContext(TemporaryDirectory())
        root = d.Path(tmp)
        self.enterContext(patch.object(d, 'PORTABLE', root))
        photo = root / 'ComfyUI/input/fp/actor_b_1.jpg'
        photo.parent.mkdir(parents=True)
        photo.touch()

    OI = {
        'MiniMaxH3ReferenceToVideo': {'input': {'required': {'clip': None, 'prompt': None, 'width': None,
            'height': None, 'length': None, 'ref_image_size': None}, 'optional': {'vae': None, 'ref_images': None}},
            'output': ['CONDITIONING', 'LATENT']},
        'MiniMaxH3AddGuide': {'input': {'required': {'positive': None, 'latent': None, 'frame_idx': None},
            'optional': {'vae': None, 'image': None}}, 'output': ['CONDITIONING']},
        'BasicGuider': {'input': {'required': {'model': None, 'conditioning': None}}, 'output': ['GUIDER']},
        'LoadImage': {'input': {'required': {'image': None}}, 'output': ['IMAGE', 'MASK']},
        'Stub': {'input': {'required': {'x': None}}, 'output': ['MODEL']},
    }

    def graph(self):
        stub = lambda: {'class_type': 'Stub', 'inputs': {'x': 1}}
        return {
            '2': stub(), '3': stub(), '15': stub(),
            '7': {'class_type': 'BasicGuider', 'inputs': {'model': ['15', 0], 'conditioning': ['5', 0]}},
            '5': {'class_type': 'MiniMaxH3ReferenceToVideo', 'inputs': {
                'clip': ['2', 0], 'prompt': 'x', 'width': 864, 'height': 480, 'length': 124,
                'ref_image_size': 'match', 'vae': ['3', 0], 'ref_images.ref_image_1': ['101', 0]}},
            '101': {'class_type': 'LoadImage', 'inputs': {'image': 'fp/actor_b_1.jpg'}},
        }

    def test_clean_graph_passes(self):
        self.assertEqual(d.precheck(self.graph(), self.OI), [])

    def test_bad_length_caught(self):
        g = self.graph()
        g['5']['inputs']['length'] = 200
        self.assertIn('17n+5', d.precheck(g, self.OI)[0])

    def test_dangling_link_caught(self):
        g = self.graph()
        g['7']['inputs']['conditioning'] = ['99', 0]
        self.assertTrue(any('99' in p for p in d.precheck(g, self.OI)))

    def test_missing_required_caught(self):
        g = self.graph()
        del g['5']['inputs']['ref_image_size']
        self.assertIn('ref_image_size', d.precheck(g, self.OI)[0])

    def test_unknown_field_caught(self):
        g = self.graph()
        g['5']['inputs']['typo_field'] = 1
        self.assertIn('typo_field', d.precheck(g, self.OI)[0])

    def test_unknown_node_caught(self):
        g = self.graph()
        g['5']['class_type'] = 'Nope'
        self.assertTrue(any('不存在' in p for p in d.precheck(g, self.OI)))

    def test_slot_out_of_range_caught(self):
        g = self.graph()
        g['7']['inputs']['conditioning'] = ['101', 5]
        self.assertTrue(any('输出' in p for p in d.precheck(g, self.OI)))

    def test_guide_without_vae_caught(self):
        g = self.graph()
        g['17'] = {'class_type': 'MiniMaxH3AddGuide', 'inputs': {
            'positive': ['5', 0], 'latent': ['5', 1], 'frame_idx': 0, 'image': ['101', 0]}}
        self.assertTrue(any('vae' in p for p in d.precheck(g, self.OI)))


if __name__ == "__main__":
    unittest.main()

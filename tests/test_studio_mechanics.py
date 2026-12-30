"""A simulated lead and a printed connector specification answer different questions."""
import unittest

from agent_ee import studio_inspection, studio_mechanics


class PinReviewTests(unittest.TestCase):
    def test_footprint_cues_are_advisory_and_follow_nominal_thickness(self):
        for family, name, width, warn in (
            ('XH', 'JST_XH_S4B-XH-A_1x04_P2.50mm_Horizontal', 1.2, True),
            ('XH', 'JST_XH_B3B-XH-AM_1x03_P2.50mm_Vertical', 1.44, False),
            ('VH', 'JST_VH_B2P-VH_1x02_P3.96mm_Vertical', 1.6, False),
            ('VH', 'JST_VH_S2P-VH_1x02_P3.96mm_Horizontal', 1.2, True),
            ('PH', 'JST_PH_B5B-PH-K_1x05_P2.00mm_Vertical', 1.2, False),
            ('PH', 'JST_PH_B5B-PH-K_1x05_P2.00mm_Vertical', 1.6, False),
            ('PH', 'JST_PH_B5B-PH-K_1x05_P2.00mm_Vertical', None, True),
        ):
            with self.subTest(footprint=name, width=width):
                bom = [dict(references='J5, J6', footprint='Connector_JST:' + name)]
                fit, warnings = studio_mechanics.describe(dict(thickness_mm=width), bom)
                self.assertEqual(bool(warnings), warn)
                self.assertEqual(fit['review'], warn)
                self.assertIn('J5, J6', fit['notes'][0])
                self.assertIn(f'e{family}.pdf', fit['notes'][0])
                self.assertEqual(fit['rows'], [])

    def test_dont_infer_body_or_lead_specs_from_an_unrelated_or_surface_mount_part(self):
        for name in ('JST_XH_B2B-XH-A_1x02_P2.50mm_Vertical',
                     'Custom:JST_XH_B2B-XH-A_1x02_P2.50mm_Vertical',
                     'Connector_JST:JST_XH_B2B-XH-A_1x02_P2.54mm_Vertical',
                     'Connector_JST:JST_XH_B2B-XH-A_1x04_P2.50mm_Vertical',
                     'Connector_JST:JST_PH_B2B-PH-SM4-TB_1x02-1MP_P2.00mm_Vertical'):
            with self.subTest(name=name):
                self.assertEqual(studio_mechanics.describe(
                    {}, [dict(references='J1', footprint=name)]), (None, []))

    def test_unknown_contact_and_overlap_are_visible_and_escaped(self):
        rows = [dict(ref='J2', number='1', state='unknown', hole_mm=None, gap_mm=None, reason='<slot>')]
        for gap, state, text in ((.014, 'clear', 'Smallest'), (-.01234, 'interference', 'beyond'),
                                 (0., 'contact', 'touches')):
            with self.subTest(state=state):
                measured = dict(ref='J7', number='1', state=state, hole_mm=.8, gap_mm=gap, reason='')
                result = dict(total=2, checked=1, reason='', rows=rows + [measured])
                fit, warnings = studio_mechanics.describe(dict(pin_fit=result, thickness_mm=1.6), [])
                self.assertIn('1 of 2', fit['summary'])
                self.assertIn(text, fit['summary'])
                self.assertEqual(len(warnings), 1 if gap > 0 else 2)
                html = studio_inspection._pin_fit(fit)
                self.assertIn('&lt;slot&gt;', html)
                self.assertNotIn('<slot>', html)
                self.assertIn(f'{gap:g} mm', html)
                self.assertIn(f'{gap:g} mm', '\n'.join(studio_mechanics.text_lines(fit)))

    def test_no_plated_pins_differs_from_a_missing_inventory(self):
        empty = dict(total=0, checked=0, rows=[], reason='')
        self.assertEqual(studio_mechanics.describe(dict(pin_fit=empty), []), (None, []))
        missing = dict(empty, reason='Inventory unavailable.')
        fit, warnings = studio_mechanics.describe(dict(pin_fit=missing), [])
        self.assertTrue(warnings)
        self.assertIn(missing['reason'], fit['notes'])

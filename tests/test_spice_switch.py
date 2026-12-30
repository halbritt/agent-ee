"""Check captured switch staging and terminal behavior on the installed simulator."""
import math
from pathlib import Path
import tempfile
import unittest

from agent_ee import native_run
from agent_ee.active_spice import capture_models
from agent_ee.storage import digest
from toolchain import require_toolchain


class SwitchTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.inputs = self.root / 'source'
        self.inputs.mkdir()

    def stage(self, text, *libraries, dialect='ngspice-ps'):
        data = dict(zip(['main.lib', 'switch.lib'], [text, *libraries]))
        for path, contents in data.items():
            (self.inputs / path).write_text(contents)
        hashes = {p: digest(self.inputs / p) for p in data}
        model = capture_models(self.inputs, hashes, list(data), dialect=dialect)
        self.assertEqual({p: digest(self.inputs / p) for p in data}, hashes)
        self.assertEqual(model['files'], hashes)
        return model['staged']

    def test_local_models_shadow_forward_included_models_and_comments_survive(self):
        main = ('.subckt left a b c\nS1 a b c 0 DEVICE\n'
                '.model device SW (ron=1 roff=2 vt=5 vh=.1)\n.ends\n'
                '.subckt right a b c\ns1 a b c 0 device\n.ends\n.include switch.lib\n')
        library = ('.MoDeL device VSwitch(RON = {1Meg}, Roff=1uOhm\n'
                   '* note on the control voltage\n+ vOff={-1V} von=+1.5mV)\n')
        staged = self.stage(main, library)
        self.assertIn('S1 a b c 0 DEVICE', staged['main.lib'])
        self.assertIn('Bae_s1 a b ', staged['main.lib'])
        self.assertIn('.include /work/models/switch.lib', staged['main.lib'])
        self.assertIn('* note on the control voltage', staged['switch.lib'])
        self.assertNotIn('\n+', staged['switch.lib'])
        self.assertEqual(self.stage(main, library, dialect='ngspice')['switch.lib'], library)

    def test_hysteretic_models_remain_native(self):
        for model in ('SW Ron=1 Roff=1Meg vt=2 vh=.1',
                      'VSWITCH Ron=1Meg Roff=.1 vt=2 vh=.1'):
            with self.subTest(model=model):
                text = f'.subckt gate a b c\nS1 a b c 0 sw1\n.model sw1 {model}\n.ends\n'
                self.assertEqual(self.stage(text)['main.lib'], text)

    def test_native_resistor_names_and_switch_defaults(self):
        text = ('.subckt gate a b c\nS1 a b c 0 sw1\nRae_s1 a b 10\n'
                '.model sw1 VSWITCH Von=1\n.ends\n')
        staged = self.stage(text)['main.lib']
        self.assertIn('Rae_S1_ c 0 1e12', staged)
        self.assertIn('Rae_s1 a b 10', staged)
        self.assertEqual(staged.splitlines()[1], self.stage(text.replace(
            'Von=1', 'Voff=0 Von=1 RON=1 ROFF=1Meg'))['main.lib'].splitlines()[1])

    def test_rewrite_cannot_hide_a_duplicate_native_switch(self):
        with self.assertRaisesRegex(ValueError, 'duplicate switch'):
            self.stage('.subckt gate a b c\nS1 a b c 0 slow\ns1 a b c 0 fast\n'
                       '.model slow VSWITCH Von=1\n.model fast SW VT=0.5 VH=0\n.ends\n')

    def test_unsupported_values_and_extra_device_fields_never_become_expressions(self):
        for options in ('Von=nan', 'Von=1e9999', 'Von=0 Voff=0', 'Ron=-1 Von=1', 'Roff=0 Von=1',
                        'Von=1 Ron={v(a)}', 'Von=1 Ron=1 ron=5', 'Voff=0 Ron=5foo', 'Von=1 TD=1n',
                        'Von=1 Ron=1V', 'Von=1Ohm', 'Von={time}', 'Von={1}Roff=1',
                        'Von=1 Ron={5ktypo}', 'Von=1 Ron={gain * 5foo}', 'Von={a + 1e9999}',
                        'Von=1 VH=.1', 'Voff=0 Ron=1u,', 'Voff=0 Ron=1e-9999'):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.stage(f'.model sel VSWITCH {options}\n')
        for instance in ('S1 a b c 0 inv extra', 'S1 a b v(x) 0 inv',
                         'S1 a b c 0 inv\ns1 a b c 0 inv', 'Bae_s1 a b I={v(a,b)}'):
            with self.subTest(instance=instance), self.assertRaises(ValueError):
                self.stage(f'.subckt gate a b c\n{instance}\n.model inv VSWITCH Ron=100 Roff=1 Von=1\n.ends\n')

    def simulate(self, circuit, command, vectors):
        require_toolchain(native=True, tools=('ngspice',))
        directory = self.root / 'scratch'
        directory.mkdir()
        (directory / 'test.cir').write_text('* Independent switch test\n' + circuit + '\n.end\n')
        (directory / 'run.sp').write_text(
            '* Control\n.control\nset ngbehavior=ps\nset numdgt=17\nset wr_singlescale\n'
            'source /work/test.cir\n' + command + '\nwrdata /work/data.tsv ' + vectors + '\nquit\n.endc\n.end\n')
        intent = native_run.Intent('ngspice', ('/usr/bin/ngspice', '-n', '-b', '/work/run.sp'), timeout=45)
        result = native_run.run(intent, inputs=self.inputs, work=directory)
        diagnostics = (result.stdout + result.stderr).decode(errors='replace')
        self.assertEqual((result['execution'], result['exit_code']), ('ok', 0), diagnostics)
        self.assertNotRegex(diagnostics.lower(), r'\b(error|warning|fatal)\b')
        return [[float(n) for n in row.split()] for row in (directory / 'data.tsv').read_text().splitlines()]

    def test_steady_state_both_threshold_polarities_and_intermediate_resistances(self):
        cases = [(ron, roff, von, voff)
                 for ron, roff in ((1e-3, 1e6), (1e6, 1e-6), (1e-5, 100.))
                 for von, voff in ((1., 0.), (0., 1.))]
        circuit = ['Vdrive drive 0 1', 'Vcontrol ctl 0 0']
        models = []
        for i, (ron, roff, von, voff) in enumerate(cases):
            models.extend([f'.subckt gate{i} p n c', 'S1 p n c 0 sw',
                           f'.model sw VSWITCH Ron={ron} Roff={roff} Von={von} Voff={voff}', '.ends'])
            circuit.extend([f'X{i} drive out{i} ctl gate{i}', f'R{i} out{i} 0 1'])
        staged = self.stage('\n'.join(models) + '\n')
        rows = self.simulate(staged['main.lib'] + '\n'.join(circuit), 'dc Vcontrol -0.25 1.25 .25',
                             ' '.join(f'v(out{i})' for i in range(len(cases))))
        self.assertEqual(len(rows), 7)
        # Fraction of the log-resistance change at quarter steps through the transition.
        fractions = (0, 0, 5/32, 1/2, 27/32, 1, 1)
        for k, (control, *voltages) in enumerate(rows):
            self.assertAlmostEqual(control, (k-1)/4)
            for measured, (ron, roff, von, voff) in zip(voltages, cases, strict=True):
                fraction = fractions[k] if von > voff else fractions[-1-k]
                resistance = roff ** (1 - fraction) * ron ** fraction
                expected = 1 / (1 + resistance)
                with self.subTest(v=control, ron=ron, roff=roff, von=von):
                    self.assertTrue(math.isclose(measured, expected, rel_tol=1e-6, abs_tol=1e-12),
                                    (measured, expected))

    def test_control_load_and_ac_slope_for_a_non_unit_span(self):
        staged = self.stage('.subckt gate p n ctl\nS1 p n ctl 0 sw\n'
                            '.model sw VSWITCH Von=3 Voff=-1 Ron=100 Roff=.01\n.ends\n')
        rows = self.simulate(staged['main.lib'] + 'Vdrive drive 0 1\nVctl src 0 DC 2 AC 1\n'
                             'Rsrc src ctl 1e12\nXgate drive output ctl gate\nRload output 0 1',
                             'ac lin 1 100 100', 'real(v(ctl)) real(v(output))')
        self.assertEqual(len(rows), 1)
        _, control, voltage = rows[0]
        self.assertAlmostEqual(control, 0.5, places=6)
        # At the midpoint R=1 Ω, with a 1 Ω load. dV/dln(R)=-1/4 and
        # the logarithmic interpolation has slope 1.5*ln(100/.01)/4 V.
        self.assertAlmostEqual(voltage, -0.25 * 1.5 * math.log(1e4) / 4 * control, places=6)

    def test_high_impedance_switch_retains_the_requested_off_resistance(self):
        staged = self.stage('.subckt gate p n ctl\nS1 p n ctl 0 sw\n'
                            '.model sw VSWITCH Von=1 Roff=10T\n.ends\n')
        rows = self.simulate(staged['main.lib'] + 'Vdrive drive 0 1\nVctl ctl 0 0\n'
                             'Xgate drive output ctl gate\nRload output 0 10T',
                             'dc Vctl 0 1 1', 'v(output)')
        self.assertEqual(len(rows), 2)
        self.assertAlmostEqual(rows[0][1], .5, places=8)
        self.assertAlmostEqual(rows[1][1], 1, places=8)

    def test_one_parameterized_model_per_instance_and_global_model_on_signed_nodes(self):
        staged = self.stage(
            '.param aesw0_ron=50\n'
            '.subckt test p+ p- c+ c- params: gain=2\n'
            'S1 p+ p- c+ c- gate\n'
            '.model gate VSWITCH (Ron={aesw0_ron * gain} Roff={1e-3 * 1k / gain} Von={gain} Voff=-1)\n'
            '.ends\n'
            '.subckt other p n c\nS2 p n c 0 gate\n.ends\n'
            '.model gate VSWITCH Ron=20 Roff=100 Von=1\n')
        circuit = ('Vdrive drive 0 1\nVcontrol ctl 0 0\n'
                   'X1 drive a ctl 0 test\nX2 drive b ctl 0 test gain=4\nX3 drive c ctl other\n'
                   'R1 a 0 1\nR2 b 0 1\nR3 c 0 1\n')
        rows = self.simulate(staged['main.lib'] + circuit, 'dc Vcontrol -1 4 5', 'v(a) v(b) v(c)')
        self.assertEqual(len(rows), 2)
        for row, resistances in zip(rows, ((.5, .25, 100), (100, 200, 20)), strict=True):
            for voltage, r in zip(row[1:], resistances, strict=True):
                self.assertAlmostEqual(voltage, 1/(1+r), places=8)

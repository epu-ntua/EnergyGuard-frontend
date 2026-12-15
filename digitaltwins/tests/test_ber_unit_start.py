"""The electrolyzer unit and start condition of a BER request: chosen on the request
form, validated with the setpoint ranges of the chosen unit, and shown to the
requester and to BER staff."""

import json

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils.module_loading import import_string

from digitaltwins.ber.services.validation import SETPOINT_RANGES, UNIT_PARTS, validate_ber_submission
from digitaltwins.models import BerExperimentRequest

from .ber_factories import VALID_EXPERIMENT, VALID_SUBMISSION, make_request, make_user

Unit = BerExperimentRequest.Unit
Start = BerExperimentRequest.Start


def power_experiment(*setpoints):
    """An experiment in watt mode with the given setpoints."""
    return [
        {'time': 0, 'command': 'set_control_mode', 'value': 'watt'},
        {'time': 1, 'command': 'set_regen_mode', 'value': 'next'},
    ] + [
        {'time': 60 * (i + 1), 'command': 'change_setpoint', 'value': setpoint}
        for i, setpoint in enumerate(setpoints)
    ]


def submission(unit=Unit.BER_14KW, start=Start.COLD, experiment=VALID_EXPERIMENT):
    return {'unit': unit, 'start': start, 'experiment': experiment}


class SetpointRangeTests(TestCase):
    def test_power_ranges_are_the_ones_ber_gave(self):
        self.assertEqual(SETPOINT_RANGES[Unit.BER_14KW]['watt'], (2000, 16000))
        self.assertEqual(SETPOINT_RANGES[Unit.CEDER_7KW]['watt'], (2000, 9000))

    def test_current_ranges_are_the_ones_ber_gave(self):
        self.assertEqual(SETPOINT_RANGES[Unit.BER_14KW]['amp'], (7.5, 145))
        self.assertEqual(SETPOINT_RANGES[Unit.CEDER_7KW]['amp'], (7.5, 145))

    def test_every_unit_has_ranges_for_every_mode_and_a_name_for_the_form(self):
        # A unit added to the model without them would break the request form and the docs
        self.assertEqual(set(SETPOINT_RANGES), set(Unit))
        self.assertEqual(set(UNIT_PARTS), set(Unit))
        for unit, ranges in SETPOINT_RANGES.items():
            with self.subTest(unit=unit):
                self.assertEqual(set(ranges), {'amp', 'watt'})

    def test_each_unit_accepts_its_own_bounds(self):
        for unit, (lo, hi) in ((Unit.BER_14KW, (2000, 16000)), (Unit.CEDER_7KW, (2000, 9000))):
            with self.subTest(unit=unit):
                cleaned, error = validate_ber_submission(submission(unit, experiment=power_experiment(lo, hi)))
                self.assertIsNone(error)
                self.assertEqual(cleaned['unit'], unit)

    def test_setpoints_outside_the_units_range_are_rejected(self):
        cases = [
            (Unit.BER_14KW, 1999), (Unit.BER_14KW, 16001),
            (Unit.CEDER_7KW, 1999), (Unit.CEDER_7KW, 9001),
            # The old lower bound is no longer allowed on either unit
            (Unit.BER_14KW, 500), (Unit.CEDER_7KW, 500),
        ]
        for unit, setpoint in cases:
            with self.subTest(unit=unit, setpoint=setpoint):
                cleaned, error = validate_ber_submission(submission(unit, experiment=power_experiment(setpoint)))
                self.assertIsNone(cleaned)
                self.assertIn('out of range', error)
                self.assertIn(Unit(unit).label, error)

    def test_a_setpoint_within_14kw_but_above_7kw_depends_on_the_unit(self):
        experiment = power_experiment(12000)
        self.assertIsNone(validate_ber_submission(submission(Unit.BER_14KW, experiment=experiment))[1])
        self.assertIsNotNone(validate_ber_submission(submission(Unit.CEDER_7KW, experiment=experiment))[1])

    def test_a_nan_setpoint_is_rejected(self):
        cleaned, error = validate_ber_submission(submission(experiment=power_experiment('nan')))
        self.assertIsNone(cleaned)
        self.assertIn('out of range', error)


class SubmissionShapeTests(TestCase):
    def test_unit_and_start_are_required_and_must_be_known(self):
        cases = {
            'the old bare list': VALID_EXPERIMENT,
            'no unit': {'start': Start.COLD, 'experiment': VALID_EXPERIMENT},
            'no start': {'unit': Unit.BER_14KW, 'experiment': VALID_EXPERIMENT},
            'unknown unit': submission(unit='ber_100kw'),
            'unknown start': submission(start='warm'),
            'empty start': submission(start=''),
            'unit not a string': submission(unit=['ber_14kw']),
            'extra field': dict(VALID_SUBMISSION, note='x'),
        }
        for name, body in cases.items():
            with self.subTest(name):
                cleaned, error = validate_ber_submission(body)
                self.assertIsNone(cleaned)
                self.assertTrue(error)


class SubmitWithUnitAndStartTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = make_user('ber-unit@example.com')

    def setUp(self):
        self.client.force_login(self.user)

    def _submit(self, body):
        return self.client.post(reverse('ber-hydrogen-submit'), data=json.dumps(body), content_type='application/json')

    def test_the_request_keeps_the_chosen_unit_and_start(self):
        response = self._submit(submission(Unit.CEDER_7KW, Start.HOT, power_experiment(8000)))

        self.assertEqual(response.status_code, 202)
        experiment_request = BerExperimentRequest.objects.get(pk=response.json()['requestId'])
        self.assertEqual(experiment_request.unit, Unit.CEDER_7KW)
        self.assertEqual(experiment_request.start, Start.HOT)
        # The stored file is the experiment only, as BER staff download it
        self.assertEqual(experiment_request.experiment_json, power_experiment(8000))

    def test_a_submission_without_unit_creates_nothing(self):
        response = self._submit(VALID_EXPERIMENT)

        self.assertEqual(response.status_code, 400)
        self.assertIn('unit', response.json()['error'])
        self.assertFalse(BerExperimentRequest.objects.exists())

    def test_the_same_file_for_another_unit_is_not_a_duplicate(self):
        first = self._submit(submission(Unit.BER_14KW)).json()['requestId']
        second = self._submit(submission(Unit.CEDER_7KW)).json()['requestId']

        self.assertNotEqual(first, second)
        self.assertEqual(BerExperimentRequest.objects.count(), 2)

    def test_earlier_requests_ran_on_the_14kw_unit_with_no_start_recorded(self):
        experiment_request = make_request(self.user)
        self.assertEqual(experiment_request.unit, Unit.BER_14KW)
        self.assertEqual(experiment_request.start, '')


class UnitAndStartPagesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = make_user('ber-unit-pages@example.com')
        cls.staff = make_user('ber-unit-staff@example.com', ber_staff=True)

    def test_form_offers_each_unit_with_its_ranges_and_each_start(self):
        self.client.force_login(self.user)
        html = self.client.get(reverse('ber-hydrogen-dt')).content.decode()

        self.assertIn('Experiment setup</h5>', html)
        # Each field is a radiogroup named by its label
        for label_id, label in (('ber-unit-label', 'Electrolyzer unit'), ('ber-start-label', 'Start condition')):
            self.assertIn(f'id="{label_id}">{label}</span>', html)
            self.assertIn(f'role="radiogroup" aria-labelledby="{label_id}"', html)
        for unit in Unit:
            self.assertIn(f'type="radio" class="ber-segmented-input" name="ber-unit" id="ber-unit-{unit.value}"', html)
        self.assertIn('BER <span class="ber-segmented-secondary">14 kW</span>', html)
        self.assertIn('CEDER <span class="ber-segmented-secondary">7 kW</span>', html)
        # Each unit carries the ranges the line under the control shows when it is chosen
        self.assertIn('data-amp="7.5–145 A" data-watt="2 000–16 000 W"', html)
        self.assertIn('data-amp="7.5–145 A" data-watt="2 000–9 000 W"', html)
        self.assertIn('data-ber-unit-specs', html)
        for start in Start:
            self.assertIn(f'name="ber-start" id="ber-start-{start.value}"', html)
            self.assertIn(f'{start.label}</label>', html)
        setup = html.index('data-ber-run-setup')
        upload = html.index('data-ber-upload-card')
        # No choice is made for the user
        self.assertNotIn('checked', html[setup:upload])
        # Setup and upload are two cards, the setup first, where "Configure an experiment" lands
        self.assertLess(html.index('id="experiment-request"'), setup)
        self.assertLess(setup, upload)
        self.assertIn('Upload Experiment JSON</h5>', html[upload:])
        # Submit, in the upload card, says why it is disabled while the setup is missing
        self.assertIn('aria-describedby="ber-submit-hint"', html[upload:])
        hint = html.index('data-ber-submit-hint>')
        self.assertIn('<a href="#experiment-request">Experiment setup</a>', html[hint:hint + 400])
        self.assertNotIn('data-ber-range', html)

    def test_documentation_gives_the_ranges_of_each_unit(self):
        self.client.force_login(self.user)
        html = self.client.get(reverse('ber-hydrogen-documentation')).content.decode()

        self.assertIn('Watt mode: 2 000–16 000 W', html)
        self.assertIn('Watt mode: 2 000–9 000 W', html)
        self.assertNotIn('500&ndash;14000', html)

    def test_requester_sees_the_unit_and_start_of_a_request(self):
        experiment_request = make_request(self.user, unit=Unit.CEDER_7KW, start=Start.HOT)
        self.client.force_login(self.user)

        detail = self.client.get(reverse('ber-hydrogen-request-detail', args=[experiment_request.pk]))
        self.assertContains(detail, 'CEDER 7 kW')
        self.assertContains(detail, 'Hot start')
        self.assertContains(self.client.get(reverse('ber-hydrogen-runs')), 'CEDER 7 kW')

    def test_staff_see_the_unit_and_start_in_the_list_and_the_panel(self):
        experiment_request = make_request(self.user, unit=Unit.CEDER_7KW, start=Start.COLD)
        self.client.force_login(self.staff)

        self.assertContains(self.client.get(reverse('ber-management-list')), 'CEDER 7 kW')
        panel = self.client.get(reverse('ber-management-panel', args=[experiment_request.pk])).content.decode()
        conditions = panel[panel.index('data-ber-run-conditions'):]
        self.assertIn('CEDER 7 kW', conditions)
        self.assertIn('Cold start', conditions)

    def test_staff_panel_says_when_no_start_was_recorded(self):
        experiment_request = make_request(self.user)
        self.client.force_login(self.staff)

        self.assertContains(self.client.get(reverse('ber-management-panel', args=[experiment_request.pk])), 'Not recorded')

    @override_settings(BER_EMAIL='ber-lab@example.com')
    def test_lab_email_names_the_unit_and_start(self):
        experiment_request = make_request(self.user, unit=Unit.CEDER_7KW, start=Start.HOT)

        import_string('digitaltwins.ber.tasks.send_ber_notification_email')(experiment_request.pk)

        self.assertIn('Electrolyzer unit: CEDER 7 kW', mail.outbox[0].body)
        self.assertIn('Start condition: Hot start', mail.outbox[0].body)

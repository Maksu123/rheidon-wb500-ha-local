import json
import unittest

from central import Central


class CentralTest(unittest.TestCase):
    def setUp(self):
        self.central = Central(16, {"current": 10})

    def test_start_uses_chosen_current_and_stop_uses_transaction(self):
        self.assertEqual(json.loads(self.central.start())[3]["chargingRate"], 10)
        self.assertIsNone(self.central.stop())
        reply = json.loads(self.central.handle('[2,"1","StartTransaction",{}]')[0])
        stop = json.loads(self.central.stop())
        self.assertEqual(stop[3]["transactionId"], reply[2]["transactionId"])

    def test_wrong_current_is_corrected_once(self):
        report = '[2,"2","ReportCurrent",{"current":16}]'
        self.assertEqual(json.loads(self.central.handle(report)[1])[3]["current"], 10)
        self.assertEqual(len(self.central.handle(report)), 1)

    def test_unchosen_mode_is_changed_to_manual_and_current_restored(self):
        snapshot = {"status": "Available", "chargingMode": "MAX", "setCurrent": 16}
        sent = self.central.handle(json.dumps([2, "4", "ReportInitSnapshot", snapshot]))
        self.assertEqual(len(sent), 2)
        mode = json.loads(sent[1])
        self.assertEqual(mode[3]["chargingMode"], "Manual")
        restored = self.central.handle(json.dumps([3, mode[1], {"status": "Accepted"}]))
        self.assertEqual(json.loads(restored[0])[3]["current"], 10)

    def test_saved_current_above_lowered_max_is_clamped(self):
        central = Central(10, {"current": 16})
        reply = central.handle('[2,"5","ReportCurrent",{"current":8}]')
        self.assertEqual(len(reply), 2)  # answered, not dropped
        self.assertEqual(json.loads(reply[1])[3]["current"], 10)

    def test_meter_values_with_stray_brace(self):
        samples = [
            {"value": "100", "measurand": "Power", "phase": phase} for phase in ("L1", "L2", "L3")
        ]
        payload = {"meterValue": [{"sampledValue": samples}]}
        self.central.handle(json.dumps([2, "3", "MeterValues", payload]) + "}")
        self.assertEqual(self.central.state["power"], 300)


if __name__ == "__main__":
    unittest.main()

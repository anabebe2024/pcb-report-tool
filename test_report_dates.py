"""Report dates are distinct from SN/production dates and require evidence."""
import unittest
from excel_dataset_builder import extract_report_dates,parse_report_date


class ReportDateTests(unittest.TestCase):
    def test_explicit_issue_time_wins_and_reference_stays_labelled(self):
        result=extract_report_dates([('报告',[['投产日期','20240101'],['报告出具时间','2025/03/04 10:45'],['批准','2025-03-05']])])
        self.assertEqual(result['report_issue_date'],'2025-03-04 10:45')
        self.assertEqual(result['report_reference_date'],'2025-03-05')
        self.assertTrue(result['report_date_evidence'])

    def test_missing_issue_is_not_filled_with_approval_or_sn_date(self):
        result=extract_report_dates([('报告',[['板名','GC202508-2690'],['生产日期','2025-08-01'],['批准','2025-11-13']])])
        self.assertEqual(result['report_issue_date'],'')
        self.assertEqual(result['report_reference_date'],'2025-11-13')

    def test_same_priority_conflict_does_not_choose_latest(self):
        result=extract_report_dates([('一',[['报告日期','2025-03-01']]),('二',[['报告日期','2025-04-01']])])
        self.assertEqual(result['report_issue_date'],'');self.assertIn('冲突',result['report_date_note'])

    def test_date_formats_serial_and_invalid_calendar(self):
        self.assertEqual(parse_report_date('2025年3月4日'),'2025-03-04')
        self.assertEqual(parse_report_date('20250304'),'2025-03-04')
        self.assertEqual(parse_report_date('43831'),'2020-01-01')
        self.assertEqual(parse_report_date('43831.5'),'2020-01-01 12:00:00')
        self.assertEqual(parse_report_date('2025-02-30'),'')
        self.assertEqual(parse_report_date('2025-03-04 25:00'),'')


if __name__=='__main__':unittest.main()

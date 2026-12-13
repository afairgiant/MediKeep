"""
A lab result saved before created_at had a default can have neither a completed
nor a created date. Such a legacy point (#1425) has no place on the time axis; it
must not stop the dated readings of the same trend from being charted.
"""

from datetime import date

from app.services.trend_chart_generator import TrendChartGenerator


def _lab_data(dates, values):
    return {
        "dates": dates,
        "values": values,
        "statuses": ["normal"] * len(values),
        "display_name": "Hemoglobin A1c (%)",
        "unit": "%",
        "ref_range_min": None,
        "ref_range_max": None,
        "statistics": {},
    }


class TestGenerateLabTestChartUndatedPoints:
    def test_dated_readings_are_still_charted(self):
        data = _lab_data([None, date(2024, 1, 1), date(2024, 6, 1)], [6.1, 5.5, 5.6])

        png = TrendChartGenerator().generate_lab_test_chart(data)

        assert png is not None
        assert png.startswith(b"\x89PNG")

    def test_no_chart_when_no_reading_has_a_date(self):
        data = _lab_data([None, None], [6.1, 5.5])

        assert TrendChartGenerator().generate_lab_test_chart(data) is None

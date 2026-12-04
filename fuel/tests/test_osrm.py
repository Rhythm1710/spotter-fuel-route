from unittest.mock import Mock, patch

from django.test import SimpleTestCase

from fuel.services.osrm import OsrmError, fetch_route

_OK = {
    "code": "Ok",
    "routes": [
        {
            "distance": 1609.344,
            "duration": 60,
            "geometry": {"coordinates": [[-74.0, 40.7], [-73.9, 40.8]]},
        }
    ],
}


def _response(status, payload=None):
    response = Mock(status_code=status)
    response.json.return_value = payload if payload is not None else {}
    return response


class OsrmRetryTests(SimpleTestCase):
    @patch("fuel.services.osrm.requests.get")
    def test_retries_a_5xx_once_when_allowed(self, get):
        get.side_effect = [_response(503), _response(200, _OK)]
        _route, calls = fetch_route(40.7, -74.0, 34.05, -118.24, retry=True)
        self.assertEqual(calls, 2)
        self.assertEqual(get.call_count, 2)

    @patch("fuel.services.osrm.requests.get")
    def test_does_not_retry_when_the_budget_is_already_spent(self, get):
        get.return_value = _response(503)
        with self.assertRaises(OsrmError):
            fetch_route(40.7, -74.0, 34.05, -118.24, retry=False)
        self.assertEqual(get.call_count, 1)

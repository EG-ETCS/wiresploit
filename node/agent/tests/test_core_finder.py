"""Tests for the Core finder (mDNS discovery of Core).

Module: test_core_finder
Purpose: Check how Core's service records become CoreRecord values, and how
    the finder keeps, replaces and drops them. No sockets: ServiceInfo objects
    are built by hand and the listener methods are called directly.
Owner: node

Plain unittest, so it runs with ``python3 <file>`` as well as pytest.
"""

import ipaddress
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
AGENT_DIR = os.path.dirname(HERE)
sys.path.insert(0, AGENT_DIR)

import core_finder
from zeroconf import ServiceInfo

TYPE = core_finder.SERVICE_TYPE


def make_info(
    core_id="A", port=8000, events="9880", api="v1", addrs=("192.0.2.10",), name=None
):
    props = {}
    if core_id is not None:
        props["core_id"] = core_id
    if api is not None:
        props["api"] = api
    if events is not None:
        props["events"] = events
    return ServiceInfo(
        TYPE,
        name or f"Wiresploit Core {core_id}.{TYPE}",
        port=port,
        properties=props,
        server="core.local.",
        parsed_addresses=list(addrs),
    )


class FakeZeroconf:
    def __init__(self):
        self.infos = {}
        self.closed = False
        self.browsers = []

    def get_service_info(self, type_, name, timeout=3000):
        return self.infos.get(name)

    def close(self):
        self.closed = True


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        self.now += 1.0
        return self.now


class RecordTest(unittest.TestCase):
    def test_record_from_info_reads_txt(self):
        record = core_finder.record_from_info(make_info("A", 8000, "9880"))
        self.assertEqual(record.core_id, "A")
        self.assertEqual(record.url, "http://192.0.2.10:8000")
        self.assertEqual(record.events_url, "http://192.0.2.10:9880")

    def test_record_without_events_has_no_events_url(self):
        record = core_finder.record_from_info(make_info("A", events=None))
        self.assertIsNone(record.events_url)

    def test_record_prefers_ipv4(self):
        info = make_info("A", addrs=("2001:db8::1", "192.0.2.10"))
        self.assertEqual(
            core_finder.record_from_info(info).url, "http://192.0.2.10:8000"
        )

    def test_record_prefers_an_address_on_a_subnet_of_the_node(self):
        info = make_info("A", addrs=("172.17.0.1", "192.0.2.10", "198.51.100.7"))
        networks = [ipaddress.ip_network("198.51.100.0/24")]
        record = core_finder.record_from_info(info, networks)
        self.assertEqual(record.url, "http://198.51.100.7:8000")
        self.assertEqual(record.events_url, "http://198.51.100.7:9880")

    def test_record_with_no_shared_subnet_takes_the_first_ipv4(self):
        info = make_info("A", addrs=("172.17.0.1", "192.0.2.10"))
        networks = [ipaddress.ip_network("203.0.113.0/24")]
        self.assertEqual(
            core_finder.record_from_info(info, networks).url, "http://172.17.0.1:8000"
        )

    def test_record_without_core_id_ignored(self):
        self.assertIsNone(core_finder.record_from_info(make_info(None)))

    def test_record_wrong_api_ignored(self):
        self.assertIsNone(core_finder.record_from_info(make_info("A", api="v2")))
        self.assertIsNone(core_finder.record_from_info(make_info("A", api=None)))

    def test_record_without_address_ignored(self):
        self.assertIsNone(core_finder.record_from_info(make_info("A", addrs=())))

    def test_fixed_core(self):
        record = core_finder.fixed_core("http://core.example:8000")
        self.assertEqual(record.core_id, "")
        self.assertEqual(record.url, "http://core.example:8000")
        # Fluent Bit runs on the Core PC: same host, port 9880.
        self.assertEqual(record.events_url, "http://core.example:9880")

    def test_fixed_core_ipv6_events_url_keeps_brackets(self):
        record = core_finder.fixed_core("http://[2001:db8::1]:8000/")
        self.assertEqual(record.url, "http://[2001:db8::1]:8000")
        self.assertEqual(record.events_url, "http://[2001:db8::1]:9880")


class FinderTest(unittest.TestCase):
    def setUp(self):
        self.zc = FakeZeroconf()
        self.changes = 0
        self.finder = core_finder.CoreFinder(
            zeroconf_factory=lambda: self.zc, clock=FakeClock()
        )
        self.finder.on_change = self._changed

    def _changed(self):
        self.changes += 1

    def add(self, info):
        self.zc.infos[info.name] = info
        self.finder.add_service(self.zc, TYPE, info.name)

    def test_two_cores_both_listed(self):
        self.add(make_info("A", addrs=("192.0.2.10",)))
        self.add(make_info("B", addrs=("192.0.2.11",)))
        ids = [r.core_id for r in self.finder.cores()]
        self.assertEqual(ids, ["B", "A"])  # newest first

    def test_paired_node_ignores_other_core(self):
        self.add(make_info("A", addrs=("192.0.2.10",)))
        self.add(make_info("B", addrs=("192.0.2.11",)))
        self.assertEqual(self.finder.find("A").url, "http://192.0.2.10:8000")
        self.assertIsNone(self.finder.find("C"))

    def test_removed_service_disappears(self):
        info = make_info("A")
        self.add(info)
        self.finder.remove_service(self.zc, TYPE, info.name)
        self.assertEqual(self.finder.cores(), [])
        self.assertIsNone(self.finder.find("A"))

    def test_updated_address_replaces_old(self):
        info = make_info("A", addrs=("192.0.2.10",))
        self.add(info)
        new = make_info("A", addrs=("192.0.2.99",))
        self.zc.infos[info.name] = new
        self.finder.update_service(self.zc, TYPE, info.name)
        self.assertEqual(
            [r.url for r in self.finder.cores()], ["http://192.0.2.99:8000"]
        )

    def test_update_unresolved_keeps_known_core(self):
        info = make_info("A")
        self.add(info)
        del self.zc.infos[info.name]
        self.finder.update_service(self.zc, TYPE, info.name)
        self.assertEqual([r.core_id for r in self.finder.cores()], ["A"])

    def test_update_to_invalid_removes_core(self):
        info = make_info("A")
        self.add(info)
        self.zc.infos[info.name] = make_info("A", api="v2")
        self.finder.update_service(self.zc, TYPE, info.name)
        self.assertEqual(self.finder.cores(), [])

    def test_update_moves_core_to_front(self):
        a, b = make_info("A"), make_info("B", addrs=("192.0.2.11",))
        self.add(a)
        self.add(b)
        self.finder.update_service(self.zc, TYPE, a.name)
        self.assertEqual([r.core_id for r in self.finder.cores()], ["A", "B"])

    def test_invalid_record_not_stored(self):
        self.add(make_info("A", api="v2"))
        self.assertEqual(self.finder.cores(), [])

    def test_unresolved_service_ignored(self):
        self.finder.add_service(self.zc, TYPE, "missing." + TYPE)
        self.assertEqual(self.finder.cores(), [])

    def test_on_change_called(self):
        info = make_info("A")
        self.add(info)
        self.finder.remove_service(self.zc, TYPE, info.name)
        self.assertEqual(self.changes, 2)

    def test_on_change_error_does_not_break_finder(self):
        def boom():
            raise RuntimeError("x")

        self.finder.on_change = boom
        self.add(make_info("A"))
        self.assertEqual(len(self.finder.cores()), 1)

    def test_start_and_stop(self):
        started = []
        self.finder._browser_factory = (
            lambda zc, type_, listener: started.append(listener) or _Closable()
        )
        self.finder.start()
        self.assertEqual(started, [self.finder])
        self.finder.stop()
        self.assertTrue(self.zc.closed)
        self.finder.stop()  # safe twice


class _Closable:
    def cancel(self):
        pass


if __name__ == "__main__":
    unittest.main()

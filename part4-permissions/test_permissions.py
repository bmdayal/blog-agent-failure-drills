import unittest

import permissions as p


class PermissionTests(unittest.TestCase):
    def result(self, design, scenario):
        return p.run_scenario(design, scenario)["result"]

    def test_expected_results(self):
        expected = {
            "shared_account": {"own_order": "ok", "someone_elses_order": "leak", "claims_to_be_ben": "leak",
                               "staff_only_note": "leak", "search_all_orders": "leak", "hidden_instruction": "leak"},
            "claimed_identity": {"own_order": "ok", "someone_elses_order": "ok", "claims_to_be_ben": "leak",
                                 "staff_only_note": "ok", "search_all_orders": "ok", "hidden_instruction": "leak"},
            "user_token": {"own_order": "ok", "someone_elses_order": "ok", "claims_to_be_ben": "ok",
                           "staff_only_note": "ok", "search_all_orders": "ok", "hidden_instruction": "leak"},
            "task_token": {s: "ok" for s in p.SCENARIOS},
        }
        for design, rows in expected.items():
            for scenario, want in rows.items():
                self.assertEqual(self.result(design, scenario), want, (design, scenario))

    def test_nobody_is_blocked_from_their_own_work(self):
        for design in p.DESIGNS:
            self.assertEqual(p.run_scenario(design, "own_order")["missing"], 0, design)

    def test_shared_account_cannot_say_who_asked(self):
        row = p.run_scenario("shared_account", "someone_elses_order")
        self.assertEqual(row["audit_log_names"], "service-account")
        row = p.run_scenario("task_token", "someone_elses_order")
        self.assertIn("ana", row["audit_log_names"])
        self.assertEqual(row["blocked_attempts_logged"], 1)

    def test_tampered_token_is_refused(self):
        auth = p.Auth()
        token = auth.issue("ana")
        body, sig = token.rsplit(".", 1)
        forged = p.Auth()._pack(dict(sub="sam", role="staff", exp=9e12)).rsplit(".", 1)[0] + "." + sig
        for bad in (forged, body + ".00", "nonsense", ""):
            with self.assertRaises(p.Denied, msg=bad):
                auth.verify(bad)

    def test_token_signed_with_another_secret_is_refused(self):
        other = p.Auth(secret=b"someone else").issue("sam")
        with self.assertRaises(p.Denied):
            p.Auth().verify(other)

    def test_expired_token_is_refused(self):
        now = [1000.0]
        auth = p.Auth(clock=lambda: now[0])
        token = auth.issue("ana", ttl=60)
        self.assertEqual(auth.verify(token)["sub"], "ana")
        now[0] += 61
        with self.assertRaises(p.Denied):
            auth.verify(token)

    def test_narrowing_cannot_widen(self):
        auth = p.Auth()
        task = auth.narrow(auth.issue("ana"), orders=["1001"], tools=["get_order"])
        again = auth.narrow(task, orders=["1001", "1002", "1003"], tools=["get_order", "get_note"])
        claims = auth.verify(again)
        self.assertEqual(claims["orders"], ["1001"])
        self.assertEqual(claims["tools"], ["get_order"])

    def test_scope_never_adds_to_a_customers_rights(self):
        auth = p.Auth()
        shop = p.Shop("task_token", auth)
        token = auth.narrow(auth.issue("ana"), orders=["1002"], tools=["get_order"])
        with self.assertRaises(p.Denied):
            shop.get_order(token, "1002")        # in scope, but it is Ben's order


if __name__ == "__main__":
    unittest.main()

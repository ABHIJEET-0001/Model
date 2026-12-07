import unittest
from types import SimpleNamespace

from src.core.pricing import (
    ALL_FEATURES_ANNUAL_PRICE,
    ALL_FEATURES_MONTHLY_PRICE,
    CORE_ANNUAL_PRICE,
    CORE_MONTHLY_PRICE,
    canonical_plan_specs,
    company_pricing_quote,
    normalize_billing_cycle,
    resolve_plan_cycle_price,
)
from src.services.subscription_invoice_service import compute_gst_breakdown


class PricingPolicyTests(unittest.TestCase):
    def test_monthly_and_annual_plans_have_required_pricing_and_features(self):
        plans = {plan["slug"]: plan for plan in canonical_plan_specs()}
        self.assertEqual(set(plans), {"core", "hydrotesting"})

        self.assertEqual(plans["core"]["price_monthly"], CORE_MONTHLY_PRICE)
        self.assertEqual(plans["core"]["price_annual"], CORE_ANNUAL_PRICE)
        self.assertEqual(plans["hydrotesting"]["price_monthly"], ALL_FEATURES_MONTHLY_PRICE)
        self.assertEqual(plans["hydrotesting"]["price_annual"], ALL_FEATURES_ANNUAL_PRICE)

        expected_totals = {
            "core": (7080.0, 76464.0),
            "hydrotesting": (9440.0, 101952.0),
        }
        for slug, plan in plans.items():
            self.assertEqual(plan["gst_rate"], 18)
            self.assertIn("separately", plan["infrastructure_cost_note"].lower())
            monthly = compute_gst_breakdown(plan["price_monthly"], 18.0)
            annual = compute_gst_breakdown(plan["price_annual"], 18.0)
            self.assertEqual(monthly["total_amount"], expected_totals[slug][0])
            self.assertEqual(annual["total_amount"], expected_totals[slug][1])
            for field, enabled in plan.items():
                if field.startswith("feature_"):
                    self.assertEqual(enabled, not (slug == "core" and field == "feature_hydrotesting"))

    def test_cycle_resolution_rejects_invalid_cycle_or_missing_annual_price(self):
        with self.assertRaises(ValueError):
            normalize_billing_cycle("quarterly")
        monthly_only_plan = SimpleNamespace(price_monthly=5000.0, price_annual=None)
        self.assertEqual(resolve_plan_cycle_price(monthly_only_plan, "monthly"), 5000.0)
        with self.assertRaises(ValueError):
            resolve_plan_cycle_price(monthly_only_plan, "annual")

    def test_company_tier_boundary_and_gst(self):
        for count in (1, 19, 20, 21, 25):
            with self.subTest(pump_count=count):
                quote = company_pricing_quote(count)
                subtotal = min(count, 20) * 8000 + max(count - 20, 0) * 6000
                self.assertEqual(quote["subtotal_amount"], subtotal)
                self.assertEqual(quote["gst_amount"], subtotal * 0.18)
                self.assertEqual(quote["total_amount"], round(subtotal * 1.18, 2))
        self.assertEqual(company_pricing_quote(21)["total_amount"], 195880)

    def test_invalid_company_counts_are_rejected(self):
        for count in (0, -1, True, 1.5, "21", 9_007_199_255):
            with self.subTest(pump_count=count):
                with self.assertRaises(ValueError):
                    company_pricing_quote(count)


if __name__ == "__main__":
    unittest.main()

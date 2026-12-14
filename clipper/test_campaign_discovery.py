import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from urllib.error import URLError
from unittest.mock import patch

from clipper import campaign_discovery, dashboard, workspace_store


CAMPAIGN_ID = "123e4567-e89b-12d3-a456-426614174000"


def listing_html(campaigns):
    payload = json.dumps({"campaigns": campaigns})
    return f"<script>self.__next_f.push([1,{json.dumps(payload)}]);</script>"


class PublicCampaignDiscoveryTests(unittest.TestCase):
    def test_parser_normalizes_and_deduplicates_campaigns(self):
        source = {
            "id": CAMPAIGN_ID,
            "title": "Sample creator campaign",
            "brand": "Sample Brand",
            "description": "A public brief",
            "type": "cpm",
            "payoutSortRaw": 0.75,
            "budgetTotalRaw": 1000,
            "budgetSpentRaw": 125,
            "availableBudgetRaw": 875,
            "creatorCountRaw": 14,
            "platforms": ["TikTok", "Instagram", "unknown"],
            "isVerified": True,
            "requiresApplication": True,
            "thumbnail": "https://evil.example/image.jpg",
        }
        html = listing_html([source, source])

        campaigns = campaign_discovery.parse_listing_html(html, "clipping")

        self.assertEqual(len(campaigns), 1)
        campaign = campaigns[0]
        self.assertEqual(campaign["campaign_url"], f"https://contentrewards.com/c/campaigns/{CAMPAIGN_ID}")
        self.assertEqual(campaign["provider_platforms"], ["tiktok", "instagram"])
        self.assertEqual(campaign["payout_rate"], 0.75)
        self.assertEqual(campaign["budget_available"], 875)
        self.assertEqual(campaign["thumbnail"], "")
        self.assertTrue(campaign["verified"])

    def test_parser_skips_invalid_ids_and_explicitly_closed_campaigns(self):
        campaigns = [
            {"id": "not-a-uuid", "title": "Invalid"},
            {"id": CAMPAIGN_ID, "title": "Closed", "status": "paused"},
        ]

        with self.assertRaises(campaign_discovery.CampaignDiscoveryError):
            campaign_discovery.parse_listing_html(listing_html(campaigns), "ugc")

    def test_refresh_failure_returns_last_successful_listings(self):
        cached = deepcopy(campaign_discovery._cache)
        source = {
            "id": CAMPAIGN_ID,
            "title": "Cached listing",
            "type": "pool",
            "budgetTotalRaw": 500,
            "availableBudgetRaw": 400,
        }
        try:
            campaign_discovery._cache.update(
                campaigns=[], checked_at=None, expires_at=0.0
            )
            with patch.object(
                campaign_discovery,
                "_fetch_page",
                side_effect=lambda category, _url: [
                    campaign_discovery._normalize_campaign(source, category)
                ],
            ):
                initial = campaign_discovery.discover_public_campaigns(force_refresh=True)
            self.assertFalse(initial["stale"])
            self.assertEqual(len(initial["campaigns"]), 1)
            self.assertEqual(initial["campaigns"][0]["categories"], ["clipping", "ugc"])

            with patch.object(campaign_discovery, "_fetch_page", side_effect=URLError("offline")):
                refreshed = campaign_discovery.discover_public_campaigns(force_refresh=True)

            self.assertTrue(refreshed["stale"])
            self.assertEqual(refreshed["campaigns"][0]["name"], "Cached listing")
            self.assertIn("offline", refreshed["message"])
        finally:
            campaign_discovery._cache.update(cached)

    def test_importing_same_provider_campaign_is_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(workspace_store, "CAMPAIGNS_FILE", Path(directory) / "campaigns.json"):
                campaign = dashboard.save_campaign({
                    "source_id": CAMPAIGN_ID,
                    "name": "First import",
                    "provider": "Content Rewards",
                    "category": "clipping",
                    "campaign_url": f"https://contentrewards.com/c/campaigns/{CAMPAIGN_ID}",
                    "payout_type": "cpm",
                    "payout_rate": 0.75,
                    "provider_platforms": ["tiktok"],
                    "verified": True,
                })
                duplicate = dashboard.save_campaign({
                    "source_id": CAMPAIGN_ID,
                    "name": "Changed listing title",
                    "provider": "Content Rewards",
                    "category": "clipping",
                    "campaign_url": f"https://contentrewards.com/c/campaigns/{CAMPAIGN_ID}",
                })

                self.assertEqual(duplicate["id"], campaign["id"])
                self.assertEqual(duplicate["name"], "First import")
                self.assertEqual(len(dashboard.load_campaigns()), 1)


if __name__ == "__main__":
    unittest.main()

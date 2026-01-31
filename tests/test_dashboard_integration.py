"""
Database integration tests for dashboard, robots.txt, and sitemap

Tests the dashboard view and service with actual database data using pytest-django.
"""

from tests.django_setup import setup_django_for_tests
setup_django_for_tests()

import pytest
import unittest
from datetime import date
import xml.etree.ElementTree as ET
from unittest.mock import Mock

from models.bulletin import Bulletin
from models.visa_cutoff_date import VisaCutoffDate
from models.enums.visa_category import VisaCategory
from models.enums.action_type import ActionType
from models.enums.country import Country
from lib.dashboard_service import get_aggregated_visa_class_data, build_seo_metadata
from webapp.views import robots_view, sitemap_view, dashboard_view


@pytest.fixture
def bulletins_with_cutoffs(clean_db):
    """Create multiple bulletins with cutoff dates for testing"""
    # Create bulletins for 3 months
    bulletin1 = Bulletin.objects.create(publication_date=date(2025, 10, 1))
    bulletin2 = Bulletin.objects.create(publication_date=date(2025, 11, 1))
    bulletin3 = Bulletin.objects.create(publication_date=date(2025, 12, 1))

    # Create family-sponsored cutoff dates
    for bulletin, cutoff in [
        (bulletin1, date(2018, 1, 1)),
        (bulletin2, date(2018, 3, 15)),
        (bulletin3, date(2018, 6, 1)),
    ]:
        VisaCutoffDate.objects.create(
            bulletin=bulletin,
            visa_category=VisaCategory.FAMILY_SPONSORED.value,
            visa_class='F1',
            action_type=ActionType.FINAL_ACTION.value,
            country=Country.ALL.value,
            cutoff_value=cutoff.strftime('%d%b%y'),
            cutoff_date=cutoff,
            is_current=False,
            is_unavailable=False,
        )

    # Create employment-based cutoff dates
    # Note: Use "2nd" format as this is what the normalizer expects
    for bulletin, cutoff in [
        (bulletin1, date(2020, 1, 1)),
        (bulletin2, date(2020, 4, 1)),
        (bulletin3, date(2020, 7, 1)),
    ]:
        VisaCutoffDate.objects.create(
            bulletin=bulletin,
            visa_category=VisaCategory.EMPLOYMENT_BASED.value,
            visa_class='2nd',
            action_type=ActionType.FINAL_ACTION.value,
            country=Country.INDIA.value,
            cutoff_value=cutoff.strftime('%d%b%y'),
            cutoff_date=cutoff,
            is_current=False,
            is_unavailable=False,
        )

    return bulletin1, bulletin2, bulletin3


@pytest.mark.django_db
class TestDashboardDatabaseIntegration:
    """Database integration tests for the dashboard service"""

    def test_get_aggregated_visa_class_data_family(self, bulletins_with_cutoffs):
        """Test aggregated data retrieval for family-sponsored visas"""
        submission_date = date(2018, 1, 1)

        data, has_data = get_aggregated_visa_class_data(
            VisaCategory.FAMILY_SPONSORED.value,
            Country.ALL.value,
            ActionType.FINAL_ACTION.value,
            submission_date
        )

        assert has_data is True
        assert len(data) >= 1

        # Find F1 data
        f1_data = next((d for d in data if 'F1' in d['visa_class_label']), None)
        assert f1_data is not None
        assert len(f1_data['dates']) == 3
        assert len(f1_data['cutoff_dates']) == 3
        assert len(f1_data['bulletin_urls']) == 3

    def test_get_aggregated_visa_class_data_employment(self, bulletins_with_cutoffs):
        """Test aggregated data retrieval for employment-based visas"""
        submission_date = date(2020, 1, 1)

        data, has_data = get_aggregated_visa_class_data(
            VisaCategory.EMPLOYMENT_BASED.value,
            Country.INDIA.value,
            ActionType.FINAL_ACTION.value,
            submission_date
        )

        assert has_data is True
        assert len(data) >= 1

        # Find EB-2 data
        eb2_data = next((d for d in data if 'EB-2' in d['visa_class_label']), None)
        assert eb2_data is not None
        assert len(eb2_data['dates']) == 3
        assert len(eb2_data['cutoff_dates']) == 3

    def test_get_aggregated_visa_class_data_empty(self, clean_db):
        """Test aggregated data retrieval with empty database"""
        data, has_data = get_aggregated_visa_class_data(
            VisaCategory.FAMILY_SPONSORED.value,
            Country.ALL.value,
            ActionType.FINAL_ACTION.value,
            date.today()
        )

        assert has_data is False
        assert len(data) == 0

    def test_get_aggregated_visa_class_data_no_matching_filters(self, bulletins_with_cutoffs):
        """Test aggregated data with filters that match no data"""
        data, has_data = get_aggregated_visa_class_data(
            VisaCategory.FAMILY_SPONSORED.value,
            Country.MEXICO.value,  # No data for Mexico in fixtures
            ActionType.FINAL_ACTION.value,
            date.today()
        )

        assert has_data is False
        assert len(data) == 0

    def test_cutoff_dates_sorted_chronologically(self, bulletins_with_cutoffs):
        """Test that cutoff dates are sorted by publication date"""
        data, _ = get_aggregated_visa_class_data(
            VisaCategory.FAMILY_SPONSORED.value,
            Country.ALL.value,
            ActionType.FINAL_ACTION.value,
            date(2018, 1, 1)
        )

        f1_data = next((d for d in data if 'F1' in d['visa_class_label']), None)
        assert f1_data is not None

        # Verify dates are in ascending order
        dates = f1_data['dates']
        assert dates == sorted(dates)

    def test_current_status_handling(self, clean_db):
        """Test handling of 'Current' (C) status cutoff dates"""
        bulletin = Bulletin.objects.create(publication_date=date(2025, 12, 1))
        VisaCutoffDate.objects.create(
            bulletin=bulletin,
            visa_category=VisaCategory.FAMILY_SPONSORED.value,
            visa_class='F2A',
            action_type=ActionType.FINAL_ACTION.value,
            country=Country.ALL.value,
            cutoff_value='C',
            cutoff_date=None,
            is_current=True,
            is_unavailable=False,
        )

        data, has_data = get_aggregated_visa_class_data(
            VisaCategory.FAMILY_SPONSORED.value,
            Country.ALL.value,
            ActionType.FINAL_ACTION.value,
            date.today()
        )

        assert has_data is True
        f2a_data = next((d for d in data if 'F2A' in d['visa_class_label']), None)
        assert f2a_data is not None
        # When current, cutoff_date is set to the publication date
        assert f2a_data['cutoff_dates'][0] == date(2025, 12, 1)

    def test_unavailable_status_handling(self, clean_db):
        """Test handling of 'Unavailable' (U) status cutoff dates"""
        bulletin = Bulletin.objects.create(publication_date=date(2025, 12, 1))
        VisaCutoffDate.objects.create(
            bulletin=bulletin,
            visa_category=VisaCategory.FAMILY_SPONSORED.value,
            visa_class='F3',
            action_type=ActionType.FINAL_ACTION.value,
            country=Country.ALL.value,
            cutoff_value='U',
            cutoff_date=None,
            is_current=False,
            is_unavailable=True,
        )

        data, has_data = get_aggregated_visa_class_data(
            VisaCategory.FAMILY_SPONSORED.value,
            Country.ALL.value,
            ActionType.FINAL_ACTION.value,
            date.today()
        )

        assert has_data is True
        f3_data = next((d for d in data if 'F3' in d['visa_class_label']), None)
        assert f3_data is not None
        # When unavailable, cutoff_date is None
        assert f3_data['cutoff_dates'][0] is None


@pytest.mark.django_db
class TestBuildSEOMetadata:
    """Test SEO metadata generation"""

    def test_build_seo_metadata_family_sponsored(self):
        """Test SEO metadata for family-sponsored category"""
        seo = build_seo_metadata(
            VisaCategory.FAMILY_SPONSORED.value,
            Country.ALL.value,
            'http://example.com/'
        )

        assert 'page_title' in seo
        assert 'page_description' in seo
        assert 'structured_data' in seo
        assert seo['category_display'] == 'Family-Sponsored'
        assert seo['country_display'] == 'Other Countries'

    def test_build_seo_metadata_employment_based(self):
        """Test SEO metadata for employment-based category"""
        seo = build_seo_metadata(
            VisaCategory.EMPLOYMENT_BASED.value,
            Country.INDIA.value,
            'http://example.com/employment-based/india/'
        )

        assert seo['category_display'] == 'Employment-Based'
        assert seo['country_display'] == 'India'
        assert 'India' in seo['page_title']
        assert 'Employment-Based' in seo['page_title']

    def test_structured_data_format(self):
        """Test structured data has required schema.org fields"""
        seo = build_seo_metadata(
            VisaCategory.FAMILY_SPONSORED.value,
            Country.ALL.value,
            'http://example.com/'
        )

        structured = seo['structured_data']
        assert structured['@context'] == 'https://schema.org'
        assert structured['@type'] == 'Dataset'
        assert 'name' in structured
        assert 'description' in structured
        assert structured['isAccessibleForFree'] is True


@pytest.mark.django_db
class TestDashboardViewIntegration:
    """Integration tests for the dashboard view with database"""

    def test_dashboard_view_with_data(self, bulletins_with_cutoffs, client, settings):
        """Test dashboard view renders correctly with database data"""
        # Disable caching for tests
        settings.CACHES = {
            'default': {'BACKEND': 'django.core.cache.backends.dummy.DummyCache'}
        }

        response = client.get('/', {
            'category': VisaCategory.FAMILY_SPONSORED.value,
            'country': Country.ALL.value,
            'action_type': ActionType.FINAL_ACTION.value,
            'submission_date': '01/01/2018',
        })

        assert response.status_code == 200
        # Check context has expected keys
        assert 'chart_data' in response.context
        assert 'visa_class_data' in response.context
        assert response.context['has_data'] is True

    def test_dashboard_view_empty_database(self, clean_db, client, settings):
        """Test dashboard view handles empty database gracefully"""
        settings.CACHES = {
            'default': {'BACKEND': 'django.core.cache.backends.dummy.DummyCache'}
        }

        response = client.get('/')

        assert response.status_code == 200
        assert response.context['has_data'] is False

    def test_dashboard_view_url_params(self, bulletins_with_cutoffs, client, settings):
        """Test dashboard view with URL path parameters"""
        settings.CACHES = {
            'default': {'BACKEND': 'django.core.cache.backends.dummy.DummyCache'}
        }

        response = client.get('/employment-based/india/')

        assert response.status_code == 200
        assert response.context['category'] == VisaCategory.EMPLOYMENT_BASED.value
        assert response.context['country'] == Country.INDIA.value


class TestRobotsTxtView(unittest.TestCase):
    """Test robots.txt view"""
    
    def test_robots_txt_returns_text(self):
        """robots.txt returns text with sitemap"""
        request = Mock()
        request.build_absolute_uri.return_value = 'http://testserver/sitemap.xml'
        
        response = robots_view(request)
        
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'text/plain')
        content = response.content.decode('utf-8')
        self.assertIn('User-agent: *', content)
        self.assertIn('Allow: /', content)
        self.assertIn('Sitemap:', content)


class TestSitemapView(unittest.TestCase):
    """Test sitemap.xml view"""
    
    def test_sitemap_returns_xml(self):
        """Sitemap returns valid XML"""
        request = Mock()
        request.build_absolute_uri.return_value = 'http://testserver/'
        
        response = sitemap_view(request)
        
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/xml')
        content = response.content.decode('utf-8')
        
        # Should be valid, parseable XML
        try:
            root = ET.fromstring(content)
            # Verify it's a urlset element
            self.assertTrue(root.tag.endswith('urlset'))
            # Should have url children
            urls = root.findall('.//{http://www.sitemaps.org/schemas/sitemap/0.9}url')
            self.assertGreater(len(urls), 0, "Sitemap should contain at least one URL")
            # Each url should have a loc element
            for url in urls:
                loc = url.find('{http://www.sitemaps.org/schemas/sitemap/0.9}loc')
                self.assertIsNotNone(loc, "Each URL should have a loc element")
        except ET.ParseError as e:
            self.fail(f"Sitemap is not valid XML: {e}")
    
    def test_sitemap_includes_key_pages(self):
        """Sitemap includes key pages"""
        request = Mock()
        request.build_absolute_uri.return_value = 'http://testserver/'
        
        response = sitemap_view(request)
        content = response.content.decode('utf-8')
        
        # Parse XML properly
        root = ET.fromstring(content)
        # Extract all loc URLs
        locs = [
            loc.text for loc in 
            root.findall('.//{http://www.sitemaps.org/schemas/sitemap/0.9}loc')
        ]
        all_urls = '\n'.join(locs)
        
        # Should include key pages
        self.assertIn('/faq/', all_urls)
        self.assertIn('/about/', all_urls)
        self.assertIn('/contact/', all_urls)
        self.assertIn('employment-based', all_urls)
        self.assertIn('family-sponsored', all_urls)


if __name__ == '__main__':
    unittest.main()

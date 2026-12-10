from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse


class HeaderNavigationTests(TestCase):
    """The shared header marks the current section on hub and admin pages."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_superuser("nav", "nav@example.com", "x-not-used-123")

    def setUp(self):
        self.client.force_login(self.user)

    def current(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return response.context["nav_section"], response.content.decode()

    def test_sections(self):
        cases = {
            reverse("dashboard"): "dashboard",
            reverse("audit_log"): "audit",
            reverse("admin:risks_risk_changelist"): "risks",
            reverse("admin:risks_control_changelist"): "controls",
            reverse("admin:registry_modelversion_changelist"): "models",
            reverse("admin:datasources_datasource_changelist"): "datasources",
            reverse("admin:index"): "registers",
        }
        for url, section in cases.items():
            with self.subTest(url=url):
                self.assertEqual(self.current(url)[0], section)

    def test_admin_pages_use_brand_header(self):
        _, html = self.current(reverse("admin:risks_risk_changelist"))
        self.assertIn('class="tm-header"', html)
        self.assertIn('aria-current="page">Risks<', html)
        self.assertIn("core/admin.css", html)

    def test_login_page_shows_no_navigation(self):
        self.client.logout()
        html = self.client.get(reverse("admin:login")).content.decode()
        self.assertIn('class="tm-header"', html)
        self.assertNotIn('class="tm-nav"', html)

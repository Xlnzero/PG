"""
URL configuration for pangran project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/4.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.contrib.sitemaps.views import sitemap
from django.urls import include, path
from django.views.generic import TemplateView

from main.sitemaps import (
    OsnGallerySitemap,
    PamGotGallerySitemap,
    PamRenderGallerySitemap,
    StaticViewSitemap,
)
from main.views import page_not_found

sitemaps = {
    "static": StaticViewSitemap,
    "pam_got": PamGotGallerySitemap,
    "pam_render": PamRenderGallerySitemap,
    "osn_gallery": OsnGallerySitemap,
}


urlpatterns = [
    path('admin/', admin.site.urls),
    path('review/', include('review.urls')),
    path('', include('main.urls')),
    path(
        'robots.txt',
        TemplateView.as_view(
            template_name="robots.txt",
            content_type="text/plain",
        ),
        name='robots-txt',
    ),
    path(
        'sitemap.xml',
        sitemap,
        {'sitemaps': sitemaps},
        name='django.contrib.sitemaps.views.sitemap',
    ),

]

handler404 = page_not_found

from django.conf import settings
from django.conf.urls.static import static

urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
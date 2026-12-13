from django.contrib import admin
from .models import ReviewGroup, ReviewPhoto


class ReviewPhotoInline(admin.TabularInline):
    model = ReviewPhoto
    extra = 0


@admin.register(ReviewGroup)
class ReviewGroupAdmin(admin.ModelAdmin):
    list_display = ("group_name", "status", "updated_at")
    list_filter = ("status",)
    inlines = [ReviewPhotoInline]

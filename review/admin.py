from django.contrib import admin
from .models import ReviewFeedback, ReviewGroup, ReviewPhoto


class ReviewPhotoInline(admin.TabularInline):
    model = ReviewPhoto
    extra = 0


@admin.register(ReviewGroup)
class ReviewGroupAdmin(admin.ModelAdmin):
    list_display = ("group_name", "status", "updated_at")
    list_filter = ("status",)
    inlines = [ReviewPhotoInline]


@admin.register(ReviewFeedback)
class ReviewFeedbackAdmin(admin.ModelAdmin):
    list_display = ("created_at", "author", "category", "group_name", "exported")
    list_filter = ("category", "exported")
    search_fields = ("message", "group_name", "author")

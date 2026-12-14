from django.urls import path
from . import views

urlpatterns = [
    path("", views.review_list, name="review_list"),
    path("<int:pk>/", views.review_detail, name="review_detail"),
    path("<int:pk>/action/", views.review_action, name="review_action"),
    path("<int:pk>/original/", views.review_original, name="review_original"),
    path("published/<int:post_pk>/original/", views.review_published_original, name="review_published_original"),
    path("published/<int:post_pk>/note/", views.review_published_note, name="review_published_note"),
    path("<int:pk>/photo/<int:photo_pk>/save/", views.review_save_photo, name="review_save_photo"),
    path("<int:pk>/photo/<int:photo_pk>/delete/", views.review_delete_photo, name="review_delete_photo"),
    path("published/<int:post_pk>/unpublish/", views.review_unpublish_post, name="review_unpublish_post"),
    path("api/push/", views.api_push, name="review_api_push"),
    path("api/status/", views.api_status, name="review_api_status"),
    path("api/ack/", views.api_ack, name="review_api_ack"),
    path("api/notify/", views.api_notify, name="review_api_notify"),
    path("feedback/add/", views.review_feedback_add, name="review_feedback_add"),
    path("api/feedback/pending/", views.api_feedback_pending, name="review_api_feedback_pending"),
    path("api/feedback/ack/", views.api_feedback_ack, name="review_api_feedback_ack"),
]

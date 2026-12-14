from django.db import models


class ReviewGroup(models.Model):
    STATUS_CHOICES = [
        ("pending", "На проверке"),
        ("approved", "Одобрено (в очередь)"),
        ("publish_now", "Опубликовать сейчас"),
        ("rework", "На доработку"),
        ("synced", "Забрано в работу"),
        ("unpublished", "Снята с публикации"),
        ("draft_rework", "Снята (на доработке)"),
    ]

    group_name = models.CharField("Группа", max_length=120, unique=True)
    status = models.CharField("Статус", max_length=20, choices=STATUS_CHOICES, default="pending")
    aspect_ratio = models.FloatField("Пропорция кадра", default=0.8)
    post_text = models.TextField("Текст публикации", blank=True)
    notes = models.TextField("Справка", blank=True)
    reviewer_comment = models.TextField("Комментарий редактора", blank=True)
    internal_note = models.TextField("Цена / внутренняя заметка", blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return f"{self.group_name} ({self.get_status_display()})"


class ReviewPhoto(models.Model):
    group = models.ForeignKey(ReviewGroup, related_name="photos", on_delete=models.CASCADE)
    image = models.ImageField("Фото", upload_to="review/%Y/%m/")
    original_image = models.ImageField("Исходник без блюра", upload_to="review_orig/%Y/%m/", blank=True, null=True)
    base_blurred_image = models.ImageField("Полный кадр с ИИ-блюром", upload_to="review_blur/%Y/%m/", blank=True, null=True)
    crop_x = models.IntegerField(default=0)
    crop_y = models.IntegerField(default=0)
    crop_w = models.IntegerField(default=0)
    crop_h = models.IntegerField(default=0)
    order = models.PositiveIntegerField("Порядок", default=0)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return f"{self.group.group_name} #{self.order}"


class ReviewFeedback(models.Model):
    CATEGORY_CHOICES = [
        ("site", "Сайт / Интерфейс"),
        ("text", "Генерация текста"),
        ("blur", "Блюр"),
        ("photo", "Фото / Кадр"),
        ("other", "Другое"),
    ]

    author = models.CharField("Автор", max_length=80, blank=True)
    category = models.CharField("Раздел", max_length=20, choices=CATEGORY_CHOICES, default="other")
    group_name = models.CharField("Группа", max_length=120, blank=True)
    page_url = models.CharField("Страница", max_length=255, blank=True)
    message = models.TextField("Замечание / предложение")
    exported = models.BooleanField("Выгружено на Я.Диск", default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"[{self.get_category_display()}] {self.author}: {self.message[:40]}"

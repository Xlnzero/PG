import hmac
import json
import os
import re
import requests
from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.core.files.base import ContentFile
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from news.models import Post, PostPhoto
from news.publish_api import unpublish_post
from .models import ReviewFeedback, ReviewGroup, ReviewPhoto


def _check_secret(request):
    secret = os.environ.get("PUBLISH_API_SECRET", "")
    got = request.headers.get("X-Publish-Secret", "")
    return bool(secret) and hmac.compare_digest(got.encode("utf-8"), secret.encode("utf-8"))


@staff_member_required
def review_list(request):
    status = request.GET.get("status", "pending")
    q = request.GET.get("q", "").strip()
    posts = []
    qs = ReviewGroup.objects.none()
    if status == "published":
        qs_posts = Post.objects.filter(status="published", source="admin").prefetch_related("photos")
        if q:
            m_ig = re.search(r"instagram\.com/(?:p|reel|tv)/([^/?#]+)", q, re.I)
            if m_ig:
                code = m_ig.group(1)
                qs_posts = qs_posts.filter(Q(instagram_permalink__icontains=code) | Q(instagram_media_id__icontains=code))
            else:
                for tok in q.split():
                    qs_posts = qs_posts.filter(
                        Q(title__icontains=tok)
                        | Q(text__icontains=tok)
                        | Q(notes__icontains=tok)
                        | Q(internal_note__icontains=tok)
                        | Q(group_name__icontains=tok)
                        | Q(instagram_permalink__icontains=tok)
                        | Q(instagram_media_id__icontains=tok)
                    )
            posts = qs_posts[:100]
        else:
            posts = qs_posts[:40]
    else:
        qs = ReviewGroup.objects.prefetch_related("photos")
        if status == "rework":
            qs = qs.filter(status__in=["rework", "draft_rework"])
        elif status in ("pending", "approved", "publish_now", "synced"):
            qs = qs.filter(status=status)
        else:
            qs = qs.exclude(status__in=["synced", "unpublished"])
    return render(request, "review/list.html", {
        "groups": qs,
        "posts": posts,
        "active_status": status,
        "search_q": q,
        "review_msg": request.session.pop("review_msg", ""),
        "counts": {
            "all": ReviewGroup.objects.exclude(status__in=["synced", "unpublished"]).count(),
            "pending": ReviewGroup.objects.filter(status="pending").count(),
            "approved": ReviewGroup.objects.filter(status="approved").count(),
            "publish_now": ReviewGroup.objects.filter(status="publish_now").count(),
            "rework": ReviewGroup.objects.filter(status__in=["rework", "draft_rework"]).count(),
            "published": Post.objects.filter(status="published", source="admin").count(),
        },
    })


@staff_member_required
def review_detail(request, pk):
    group = get_object_or_404(ReviewGroup.objects.prefetch_related("photos"), pk=pk)
    return render(request, "review/detail.html", {
        "group": group,
        "photos": group.photos.all(),
    })


@staff_member_required
@require_POST
def review_action(request, pk):
    group = get_object_or_404(ReviewGroup, pk=pk)
    group.post_text = request.POST.get("post_text", group.post_text).strip()
    if "internal_note" in request.POST:
        group.internal_note = request.POST.get("internal_note", "").strip()
    if "reviewer_comment" in request.POST:
        group.reviewer_comment = request.POST.get("reviewer_comment", "").strip()
    action = request.POST.get("action", "")
    if action == "approve":
        group.status = "approved"
    elif action == "publish_now":
        group.status = "publish_now"
    elif action == "rework":
        group.status = "rework"
    group.save()
    return redirect("/review/?status=pending")


@staff_member_required
@require_POST
def review_unpublish_post(request, post_pk):
    post = get_object_or_404(Post, pk=post_pk, status="published", source="admin")
    group_name = (post.group_name or "").strip()
    if group_name:
        full_text = f"{post.title.strip()}\n\n{post.text.strip()}".strip() if post.title.strip() else post.text.strip()
        grp, _ = ReviewGroup.objects.get_or_create(group_name=group_name)
        for p in grp.photos.all():
            for f in (p.image, p.original_image, p.base_blurred_image):
                if f:
                    f.delete(save=False)
        grp.photos.all().delete()
        for pp in post.photos.all():
            if pp.image:
                rp = ReviewPhoto(group=grp, order=pp.order)
                with pp.image.open("rb") as pf:
                    rp.image.save(os.path.basename(pp.image.name), ContentFile(pf.read()), save=False)
                if pp.original_image:
                    with pp.original_image.open("rb") as opf:
                        rp.original_image.save(os.path.basename(pp.original_image.name), ContentFile(opf.read()), save=False)
                rp.save()
        grp.post_text = full_text
        grp.notes = post.notes
        grp.internal_note = post.internal_note
        grp.status = "draft_rework"
        grp.reviewer_comment = "Снято с публикации из панели менеджера"
        grp.save()

    res = unpublish_post(post)
    parts = [
        f"Сайт: {res.get('site', '—')}",
        f"Instagram: {res.get('instagram', 'не был опубликован' if not res.get('instagram_id') else '—')}",
        f"Telegram: {res.get('telegram', 'номера сообщений не сохранены (для старых постов удали вручную)')}",
    ]
    if group_name:
        parts.append(f"группа {group_name} перенесена во вкладку «На доработку»")
    request.session["review_msg"] = "🗑 Публикация обработана: " + " · ".join(parts)
    return redirect("/review/?status=published")


@staff_member_required
@require_POST
def review_save_photo(request, pk, photo_pk):
    photo = get_object_or_404(ReviewPhoto, pk=photo_pk, group_id=pk)
    f = request.FILES.get("image")
    if not f:
        return JsonResponse({"ok": False, "error": "Нет файла"}, status=400)

    old_name = photo.image.name
    base_name = os.path.basename(old_name) if old_name else f"photo_{photo.pk}.jpg"
    if old_name:
        photo.image.storage.delete(old_name)
    photo.image.save(base_name, ContentFile(f.read()), save=False)

    for field in ("crop_x", "crop_y", "crop_w", "crop_h"):
        if field in request.POST:
            try:
                setattr(photo, field, int(float(request.POST[field])))
            except ValueError:
                pass

    photo.save()
    return JsonResponse({
        "ok": True,
        "url": photo.image.url,
        "crop_x": photo.crop_x,
        "crop_y": photo.crop_y,
        "crop_w": photo.crop_w,
        "crop_h": photo.crop_h,
    })


@staff_member_required
@require_POST
def review_delete_photo(request, pk, photo_pk):
    photo = get_object_or_404(ReviewPhoto, pk=photo_pk, group_id=pk)
    for f in (photo.image, photo.original_image, photo.base_blurred_image):
        if f:
            f.delete(save=False)
    photo.delete()
    return JsonResponse({"ok": True})


@csrf_exempt
@require_POST
def api_push(request):
    if not _check_secret(request):
        return JsonResponse({"ok": False, "error": "forbidden"}, status=403)
    group_name = request.POST.get("group_name", "").strip()
    post_text = request.POST.get("post_text", "").strip()
    notes = request.POST.get("notes", "").strip()
    files = request.FILES.getlist("photos")
    orig_files = request.FILES.getlist("originals")
    blur_files = request.FILES.getlist("base_blurred")

    if not group_name or not files:
        return JsonResponse({"ok": False, "error": "Нужны group_name и photos"}, status=400)

    try:
        ratio = float(request.POST.get("aspect_ratio", "0.8"))
    except ValueError:
        ratio = 0.8
    ratio = min(1.91, max(0.8, ratio))

    crops = []
    if request.POST.get("crops"):
        try:
            crops = json.loads(request.POST["crops"])
        except Exception:
            crops = []

    group, _ = ReviewGroup.objects.get_or_create(group_name=group_name)
    for old_p in group.photos.all():
        for f in (old_p.image, old_p.original_image, old_p.base_blurred_image):
            if f:
                f.delete(save=False)
        old_p.delete()

    group.post_text = post_text
    group.notes = notes
    group.aspect_ratio = ratio
    group.reviewer_comment = ""
    group.status = "pending"
    group.save()

    orig_map = {os.path.basename(f.name): f for f in orig_files}
    blur_map = {os.path.basename(f.name): f for f in blur_files}
    for idx, f in enumerate(files[:10]):
        bn = os.path.basename(f.name)
        orig_f = orig_map.get(bn) or (orig_files[idx] if idx < len(orig_files) else None)
        blur_f = blur_map.get(bn) or (blur_files[idx] if idx < len(blur_files) else None)
        c = crops[idx] if idx < len(crops) and isinstance(crops[idx], dict) else {}
        ReviewPhoto.objects.create(
            group=group,
            image=f,
            original_image=orig_f,
            base_blurred_image=blur_f,
            crop_x=int(c.get("x", 0)),
            crop_y=int(c.get("y", 0)),
            crop_w=int(c.get("w", 0)),
            crop_h=int(c.get("h", 0)),
            order=idx,
        )

    return JsonResponse({"ok": True, "id": group.pk, "url": f"/review/{group.pk}/"})


@csrf_exempt
def api_status(request):
    if not _check_secret(request):
        return JsonResponse({"ok": False, "error": "forbidden"}, status=403)
    active = ReviewGroup.objects.exclude(status="synced").prefetch_related("photos")
    items = []
    for g in active:
        items.append({
            "id": g.pk,
            "group_name": g.group_name,
            "status": g.status,
            "aspect_ratio": g.aspect_ratio,
            "post_text": g.post_text,
            "notes": g.notes,
            "internal_note": g.internal_note,
            "reviewer_comment": g.reviewer_comment,
            "photos": [
                {
                    "name": os.path.basename(p.image.name),
                    "path": p.image.url,
                    "url": settings.SITE_URL.rstrip("/") + p.image.url,
                }
                for p in g.photos.all()
            ],
        })
    return JsonResponse({
        "ok": True,
        "counts": {
            "pending": active.filter(status="pending").count(),
            "approved": active.filter(status="approved").count(),
            "publish_now": active.filter(status="publish_now").count(),
            "rework": active.filter(status="rework").count(),
        },
        "groups": items,
    })


@csrf_exempt
@require_POST
def api_ack(request):
    if not _check_secret(request):
        return JsonResponse({"ok": False, "error": "forbidden"}, status=403)
    name = request.POST.get("group_name", "").strip()
    group = ReviewGroup.objects.filter(group_name=name).first()
    if not group:
        return JsonResponse({"ok": False, "error": "not found"}, status=404)
    for p in group.photos.all():
        for f in (p.image, p.original_image, p.base_blurred_image):
            if f:
                f.delete(save=False)
    group.photos.all().delete()
    group.status = "synced"
    group.save(update_fields=["status", "updated_at"])
    return JsonResponse({"ok": True})


@csrf_exempt
@require_POST
def api_notify(request):
    if not _check_secret(request):
        return JsonResponse({"ok": False, "error": "forbidden"}, status=403)
    token = settings.TELEGRAM_BOT_TOKEN
    chat = os.environ.get("TELEGRAM_REVIEW_CHAT_ID", "").strip()
    text = request.POST.get("text", "").strip()[:4000]
    if not (token and chat and text):
        return JsonResponse({"ok": False, "error": "нет TELEGRAM_BOT_TOKEN, TELEGRAM_REVIEW_CHAT_ID или текста"}, status=400)
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data={"chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": "true"},
            timeout=30,
        )
        j = r.json()
    except Exception as e:
        return JsonResponse({"ok": False, "error": str(e).replace(token, "***")[:300]}, status=502)
    if not j.get("ok"):
        return JsonResponse({
            "ok": False,
            "error": str(j.get("description")),
            "migrate_to": (j.get("parameters") or {}).get("migrate_to_chat_id"),
        }, status=502)
    return JsonResponse({"ok": True})


@staff_member_required
@require_POST
def review_feedback_add(request):
    msg = request.POST.get("message", "").strip()
    if not msg:
        return JsonResponse({"ok": False, "error": "Введите текст правки"}, status=400)
    cat = request.POST.get("category", "other").strip()
    allowed = {c[0] for c in ReviewFeedback.CATEGORY_CHOICES}
    if cat not in allowed:
        cat = "other"
    fb = ReviewFeedback.objects.create(
        author=request.user.username or "staff",
        category=cat,
        group_name=request.POST.get("group_name", "").strip()[:120],
        page_url=request.POST.get("page_url", "").strip()[:255],
        message=msg,
    )
    return JsonResponse({"ok": True, "id": fb.pk})


@csrf_exempt
def api_feedback_pending(request):
    if not _check_secret(request):
        return JsonResponse({"ok": False, "error": "forbidden"}, status=403)
    qs = ReviewFeedback.objects.filter(exported=False).order_by("created_at", "id")
    items = [
        {
            "id": fb.pk,
            "author": fb.author,
            "category": fb.category,
            "category_label": fb.get_category_display(),
            "group_name": fb.group_name,
            "page_url": fb.page_url,
            "message": fb.message,
            "created_at": fb.created_at.strftime("%Y-%m-%d %H:%M"),
        }
        for fb in qs
    ]
    return JsonResponse({"ok": True, "items": items})


@csrf_exempt
@require_POST
def api_feedback_ack(request):
    if not _check_secret(request):
        return JsonResponse({"ok": False, "error": "forbidden"}, status=403)
    raw = request.POST.get("ids", "").strip()
    try:
        ids = [int(x) for x in json.loads(raw)] if raw.startswith("[") else [int(x) for x in raw.split(",") if x.strip()]
    except Exception:
        return JsonResponse({"ok": False, "error": "bad ids"}, status=400)
    if ids:
        ReviewFeedback.objects.filter(pk__in=ids).update(exported=True)
    return JsonResponse({"ok": True, "count": len(ids)})


@staff_member_required
def review_original(request, pk):
    group = get_object_or_404(ReviewGroup.objects.prefetch_related("photos"), pk=pk)
    photos = []
    for p in group.photos.all():
        url = p.original_image.url if p.original_image else p.image.url
        photos.append({"url": url, "is_orig": bool(p.original_image), "blur_url": p.image.url})
    return render(request, "review/original.html", {
        "mode": "review",
        "title_name": group.group_name,
        "back_url": f"/review/{group.pk}/",
        "notes": group.notes,
        "post_text": group.post_text,
        "internal_note": group.internal_note,
        "photos": photos,
        "group": group,
    })


@staff_member_required
def review_published_original(request, post_pk):
    post = get_object_or_404(Post.objects.prefetch_related("photos"), pk=post_pk, status="published", source="admin")
    photos = []
    for p in post.photos.all():
        url = p.original_image.url if p.original_image else p.image.url
        photos.append({"url": url, "is_orig": bool(p.original_image), "blur_url": p.image.url})
    full_text = f"{post.title.strip()}\n\n{post.text.strip()}".strip() if post.title.strip() else post.text.strip()
    return render(request, "review/original.html", {
        "mode": "published",
        "title_name": post.group_name or post.title or f"Пост #{post.pk}",
        "back_url": "/review/?status=published",
        "notes": post.notes,
        "post_text": full_text,
        "internal_note": post.internal_note,
        "photos": photos,
        "post": post,
    })


@staff_member_required
@require_POST
def review_published_note(request, post_pk):
    post = get_object_or_404(Post, pk=post_pk, status="published", source="admin")
    post.internal_note = request.POST.get("internal_note", "").strip()
    post.save(update_fields=["internal_note"])
    if request.POST.get("next"):
        request.session["review_msg"] = "💾 Внутренняя заметка сохранена."
        return redirect(request.POST["next"])
    return JsonResponse({"ok": True, "internal_note": post.internal_note})

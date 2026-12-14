import hmac
import json
import re
import requests
import os

from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .instagram import publish_post, clean, delete_media
from .models import Post, PostPhoto


@csrf_exempt
@require_POST
def api_publish(request):
    """Приём готовой публикации от диспетчера. Защита: секрет в заголовке."""
    secret = os.environ.get("PUBLISH_API_SECRET", "")
    got = request.headers.get("X-Publish-Secret", "")
    if not secret or not hmac.compare_digest(got.encode("utf-8"), secret.encode("utf-8")):
        return JsonResponse({"ok": False, "error": "forbidden"}, status=403)

    title = request.POST.get("title", "").strip()
    text = request.POST.get("text", "").strip()
    files = request.FILES.getlist("photos")
    if not text or not files:
        return JsonResponse({"ok": False, "error": "нужны text и photos"}, status=400)

    group_name = request.POST.get("group_name", "").strip()[:120]
    notes = request.POST.get("notes", "").strip()
    internal_note = request.POST.get("internal_note", "").strip()
    orig_files = request.FILES.getlist("originals")
    orig_map = {os.path.basename(f.name): f for f in orig_files}
    post = Post.objects.create(
        title=title[:200], text=text, status="published", source="admin",
        group_name=group_name, notes=notes, internal_note=internal_note,
    )
    for i, f in enumerate(files[:10]):
        bn = os.path.basename(f.name)
        orig_f = orig_map.get(bn) or (orig_files[i] if i < len(orig_files) else None)
        PostPhoto.objects.create(post=post, image=f, original_image=orig_f, order=i)

    result = {"ok": True, "post_id": post.pk,
              "url": settings.SITE_URL.rstrip("/") + "/news/" + post.slug + "/"}
    if request.POST.get("instagram") == "1":
        try:
            result["instagram_id"] = publish_post(post)
            if post.instagram_permalink:
                result["instagram_url"] = post.instagram_permalink
        except Exception as e:
            post.instagram_error = clean(e)[:1000]
            post.save(update_fields=["instagram_error"])
            result["instagram_error"] = post.instagram_error
    caption = request.POST.get("tg_caption", "").replace("@@LINK@@", result["url"])
    if caption and settings.TELEGRAM_BOT_TOKEN and settings.TELEGRAM_CHANNEL_ID:
        try:
            ids = send_telegram(post, caption)
            post.published_to_telegram = True
            post.telegram_ids = ",".join(str(x) for x in ids)
            post.save(update_fields=["published_to_telegram", "telegram_ids"])
            result["telegram"] = "ok"
            result["telegram_ids"] = ids
        except Exception as e:
            result["telegram_error"] = str(e).replace(settings.TELEGRAM_BOT_TOKEN, "***")[:300]
    return JsonResponse(result)


def send_telegram(post, caption):
    """Отправляет пост в канал и возвращает номера отправленных сообщений."""
    api = "https://api.telegram.org/bot" + settings.TELEGRAM_BOT_TOKEN
    chat = settings.TELEGRAM_CHANNEL_ID
    photos = list(post.photos.all())[:10]
    blobs = []
    for p in photos:
        p.image.open("rb")
        blobs.append((p.image.name.split("/")[-1], p.image.read()))
        p.image.close()
    if len(blobs) == 1:
        r = requests.post(api + "/sendPhoto", data={"chat_id": chat, "caption": caption},
                          files={"photo": blobs[0]}, timeout=120)
    else:
        media, files = [], {}
        for i, b in enumerate(blobs):
            files["f%d" % i] = b
            m = {"type": "photo", "media": "attach://f%d" % i}
            if i == 0:
                m["caption"] = caption
            media.append(m)
        r = requests.post(api + "/sendMediaGroup",
                          data={"chat_id": chat, "media": json.dumps(media)},
                          files=files, timeout=180)
    j = r.json()
    if not j.get("ok"):
        raise RuntimeError("Telegram: " + str(j.get("description")))
    res = j.get("result")
    if isinstance(res, list):
        return [m.get("message_id") for m in res if m.get("message_id")]
    if isinstance(res, dict) and res.get("message_id"):
        return [res["message_id"]]
    return []


def _secret_ok(request):
    secret = os.environ.get("PUBLISH_API_SECRET", "")
    got = request.headers.get("X-Publish-Secret", "")
    return bool(secret) and hmac.compare_digest(got.encode("utf-8"), secret.encode("utf-8"))


def _slug_from(value):
    m = re.search(r"/news/([^/]+)/?", value or "")
    return m.group(1) if m else (value or "").strip()


def unpublish_post(post, ig_id="", tg_ids=None):
    """Удаляет публикацию из Instagram, Telegram и с сайта (вместе с файлами фото)."""
    ig_id = (ig_id or (post.instagram_media_id if post else "") or "").strip()
    if tg_ids is None:
        tg_ids = [int(x) for x in re.findall(r"\d+", post.telegram_ids)] if post and post.telegram_ids else []
    result = {"ok": True, "post_found": post is not None, "instagram_id": ig_id, "telegram_ids": tg_ids}

    if ig_id:
        try:
            delete_media(ig_id)
            result["instagram"] = "удалено"
        except Exception as e:
            result["instagram"] = "ошибка: " + clean(e)[:300]

    token = settings.TELEGRAM_BOT_TOKEN
    if tg_ids and token and settings.TELEGRAM_CHANNEL_ID:
        done, failed = [], []
        for mid in tg_ids:
            try:
                r = requests.post("https://api.telegram.org/bot" + token + "/deleteMessage",
                                  data={"chat_id": settings.TELEGRAM_CHANNEL_ID, "message_id": mid}, timeout=30)
                j = r.json()
                if j.get("ok"):
                    done.append(mid)
                else:
                    failed.append("%s: %s" % (mid, j.get("description")))
            except Exception as e:
                failed.append("%s: %s" % (mid, str(e).replace(token, "***")[:100]))
        result["telegram"] = "удалено: %d" % len(done) + ("; ошибки: " + " | ".join(failed) if failed else "")
    elif tg_ids:
        result["telegram"] = "не удалено: нет токена или id канала"

    if post is not None:
        for p in post.photos.all():
            for f in (p.image, p.original_image):
                if f:
                    f.delete(save=False)
        post.delete()
        result["site"] = "удалён"
    else:
        result["site"] = "пост не найден (возможно, уже удалён)"
    return result


@csrf_exempt
@require_POST
def api_unpublish(request):
    """Удаление публикации: Instagram, сообщения Telegram и пост на сайте.
    Защита: секрет в заголовке. Параметры: site_url (или slug), telegram_ids (через запятую),
    instagram_id (необязательно: иначе берётся из поста), dry_run=1 (только показать, что будет удалено).
    Удаляются только посты, созданные через API (source=admin)."""
    if not _secret_ok(request):
        return JsonResponse({"ok": False, "error": "forbidden"}, status=403)
    slug = _slug_from(request.POST.get("site_url") or request.POST.get("slug") or "")
    post = Post.objects.filter(slug=slug).first() if slug else None
    if post is not None and post.source != "admin":
        return JsonResponse({"ok": False, "error": "пост не из API (source=%s), не удаляю" % post.source}, status=400)
    ig_id = (request.POST.get("instagram_id") or (post.instagram_media_id if post else "") or "").strip()
    raw_tg = request.POST.get("telegram_ids", "")
    tg_ids = [int(x) for x in re.findall(r"\d+", raw_tg)] if raw_tg else None
    if request.POST.get("dry_run") == "1":
        if tg_ids is None:
            tg_ids = [int(x) for x in re.findall(r"\d+", post.telegram_ids)] if post and post.telegram_ids else []
        return JsonResponse({"ok": True, "dry_run": True, "post_found": post is not None, "instagram_id": ig_id, "telegram_ids": tg_ids})
    return JsonResponse(unpublish_post(post, ig_id=ig_id, tg_ids=tg_ids))


@csrf_exempt
@require_POST
def api_notify(request):
    """Сообщение в служебную группу Telegram. Защита: тот же секрет."""
    secret = os.environ.get("PUBLISH_API_SECRET", "")
    got = request.headers.get("X-Publish-Secret", "")
    if not secret or not hmac.compare_digest(got.encode("utf-8"), secret.encode("utf-8")):
        return JsonResponse({"ok": False, "error": "forbidden"}, status=403)
    token = settings.TELEGRAM_BOT_TOKEN
    chat = os.environ.get("TELEGRAM_NOTIFY_CHAT_ID", "")
    text = request.POST.get("text", "").strip()[:4000]
    if not (token and chat and text):
        return JsonResponse({"ok": False, "error": "нет токена, chat id или текста"}, status=400)
    try:
        r = requests.post("https://api.telegram.org/bot" + token + "/sendMessage",
                          data={"chat_id": chat, "text": text}, timeout=30)
        j = r.json()
    except Exception as e:
        return JsonResponse({"ok": False, "error": str(e).replace(token, "***")[:300]}, status=502)
    if not j.get("ok"):
        return JsonResponse({"ok": False, "error": str(j.get("description")),
                             "migrate_to": (j.get("parameters") or {}).get("migrate_to_chat_id")}, status=502)
    return JsonResponse({"ok": True})


def _fetch_permalink(media_id):
    from .instagram import _call
    try:
        return (_call("GET", media_id, fields="permalink").get("permalink") or "").strip()[:255]
    except Exception:
        return ""


@csrf_exempt
@require_POST
def api_backfill(request):
    """One-off fill of OLD posts. Fills only EMPTY fields. dry_run=1 saves nothing.
    Params: site_url, group_name, notes, internal_note, telegram_ids, instagram_id."""
    if not _secret_ok(request):
        return JsonResponse({"ok": False, "error": "forbidden"}, status=403)
    slug = _slug_from(request.POST.get("site_url") or request.POST.get("slug") or "")
    post = Post.objects.filter(slug=slug).first() if slug else None
    if post is None:
        return JsonResponse({"ok": False, "error": "post not found", "slug": slug}, status=404)
    if post.source != "admin":
        return JsonResponse({"ok": False, "error": "source=%s, skip" % post.source}, status=400)
    changes = {}
    for f in ("group_name", "notes", "internal_note", "telegram_ids"):
        val = request.POST.get(f, "").strip()
        if f == "group_name":
            val = val[:120]
        if f == "telegram_ids":
            val = val[:200]
        if val and not getattr(post, f):
            changes[f] = val
    ig_id = request.POST.get("instagram_id", "").strip()[:100]
    if ig_id and not post.instagram_media_id:
        changes["instagram_media_id"] = ig_id
        changes["published_to_instagram"] = True
    media_id = changes.get("instagram_media_id") or post.instagram_media_id
    if media_id and not post.instagram_permalink:
        link = _fetch_permalink(media_id)
        if link:
            changes["instagram_permalink"] = link
    dry = request.POST.get("dry_run") == "1"

    photos = list(post.photos.all())
    try:
        pc = int(request.POST.get("photos_count", "-1"))
    except ValueError:
        pc = -1
    ok_count = (pc == len(photos))
    missing = [i for i, p in enumerate(photos) if not p.original_image] if ok_count else []
    saved = []
    if ok_count and not dry:
        idxs = request.POST.getlist("orig_idx")
        ofiles = request.FILES.getlist("originals")
        for ix, f in zip(idxs, ofiles):
            try:
                ix = int(ix)
            except ValueError:
                continue
            if 0 <= ix < len(photos) and not photos[ix].original_image:
                photos[ix].original_image.save(os.path.basename(f.name), f, save=True)
                saved.append(ix)
    if changes and not dry:
        for k, v in changes.items():
            setattr(post, k, v)
        post.save(update_fields=list(changes.keys()))
    return JsonResponse({"ok": True, "dry_run": dry, "post_id": post.pk,
                         "fields": sorted(changes.keys()),
                         "permalink": changes.get("instagram_permalink", ""),
                         "missing_originals": missing, "orig_saved": saved, "photos_on_site": len(photos)})
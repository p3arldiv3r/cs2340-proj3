from django.apps import AppConfig


class AssistantConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'assistant'

    def ready(self):
        from django.contrib.auth.signals import user_logged_in

        def keep_signed_in(sender, request, user, **kwargs):
            # Suggestions made before signing in shorten the visitor's session to
            # "until the browser closes". Signing in restores the normal length.
            if request is not None and request.session.get_expire_at_browser_close():
                request.session.set_expiry(None)

        user_logged_in.connect(keep_signed_in, dispatch_uid='assistant_keep_signed_in')

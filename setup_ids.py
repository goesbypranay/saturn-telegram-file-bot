"""Run locally while the bot is stopped. Print IDs, never auto-enroll anyone."""
import os
from bot import Telegram, APIError

api = Telegram(os.environ.get('BOT_TOKEN', ''))
try:
    me = api.call('getMe')
    api.call('deleteWebhook', drop_pending_updates=False)
    print(f'Bot: @{me["username"]}. Send it /start, and publish a test post in your private storage channel. Match the IDs to your own messages; never use an unknown sender.')
    offset = None
    while True:
        params = {'timeout': 25, 'allowed_updates': ['message', 'channel_post']}
        if offset is not None:
            params['offset'] = offset
        for update in api.call('getUpdates', **params):
            offset = update['update_id'] + 1
            msg = update.get('message') or update.get('channel_post') or {}
            chat = msg.get('chat') or {}
            if chat.get('type') == 'private' and (msg.get('text') or '').startswith('/start'):
                print('Private sender:', (msg.get('from') or {}).get('first_name'), 'OWNER_ID candidate:', chat.get('id'))
            elif chat.get('type') == 'channel':
                print('Channel:', chat.get('title'), 'STORAGE_CHANNEL_ID candidate:', chat.get('id'))
except KeyboardInterrupt:
    print('Stopped. Enter the verified IDs manually into .env.')
except APIError as exc:
    print(exc)

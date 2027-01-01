"""The 3D printer card, served by the integration and loaded by the frontend itself.

The address carries a digest of the files, so a browser never shows an old card
after an update and may otherwise keep it. No dashboard resource and no copy
under ``www`` is needed.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.util.hass_dict import HassKey

from .const import CONF_CARD, DEFAULT_CARD, DOMAIN
from .coordinator import PrusaConnectConfigEntry

FOLDER = Path(__file__).parent / "frontend"
SCRIPT = "prusa-connect-printer-card.js"

DATA_CARD_URL: HassKey[str] = HassKey(f"{DOMAIN}_card_url")
# The config entries that want the card: several servers share one.
DATA_CARD_USERS: HassKey[set[str]] = HassKey(f"{DOMAIN}_card_users")


def _digest() -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in FOLDER.rglob("*") if p.is_file()):
        digest.update(path.relative_to(FOLDER).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


async def _async_card_url(hass: HomeAssistant) -> str:
    if (url := hass.data.get(DATA_CARD_URL)) is None:
        base = f"/{DOMAIN}_frontend/{await hass.async_add_executor_job(_digest)}"
        url = hass.data[DATA_CARD_URL] = f"{base}/{SCRIPT}"
        await hass.http.async_register_static_paths([StaticPathConfig(base, str(FOLDER), True)])
    return url


async def async_register_card(hass: HomeAssistant, entry: PrusaConnectConfigEntry) -> None:
    """Load the card in every dashboard until no loaded entry wants it."""
    if not entry.options.get(CONF_CARD, DEFAULT_CARD) or frontend.DATA_EXTRA_MODULE_URL not in hass.data:
        return
    url = await _async_card_url(hass)
    users = hass.data.setdefault(DATA_CARD_USERS, set())
    if not users:
        frontend.add_extra_js_url(hass, url)
    users.add(entry.entry_id)

    def _remove() -> None:
        users.discard(entry.entry_id)
        if not users:
            frontend.remove_extra_js_url(hass, url)

    entry.async_on_unload(_remove)

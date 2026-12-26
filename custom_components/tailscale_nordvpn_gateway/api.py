"""Supervisor client wrapper for the gateway add-on."""
from __future__ import annotations

import asyncio
from contextlib import aclosing
from typing import Any

from aiohasupervisor import SupervisorError
from aiohasupervisor.models import AddonsOptions
from homeassistant.components.hassio import get_supervisor_client
from homeassistant.core import HomeAssistant


class GatewayApiError(Exception):
    """Raised when a Supervisor client request fails."""


class GatewayApi:
    def __init__(self, supervisor_client: Any, app_slug: str) -> None:
        self._client = supervisor_client
        self.app_slug = app_slug

    @classmethod
    async def discover(cls, hass: HomeAssistant) -> tuple["GatewayApi", Any]:
        """Find the installed gateway add-on using Home Assistant's Supervisor client."""
        client = get_supervisor_client(hass)
        try:
            async with asyncio.timeout(15):
                apps = await client.addons.list()
        except (SupervisorError, TimeoutError) as err:
            raise GatewayApiError(
                f"Cannot contact Home Assistant Supervisor: {err}"
            ) from err

        matches = [
            app for app in apps
            if app.slug.endswith("tailscale_nordvpn_gateway")
            or app.name == "Tailscale NordVPN Exit Gateway"
        ]
        if len(matches) != 1:
            raise GatewayApiError(
                "Expected exactly one installed Tailscale NordVPN Gateway add-on; "
                f"found {len(matches)}"
            )
        return cls(client, matches[0].slug), matches[0]

    async def get_info(self) -> dict[str, Any]:
        """Return the fields used by the integration from the installed add-on."""
        try:
            async with asyncio.timeout(20):
                info = await self._client.addons.addon_info(self.app_slug)
        except (SupervisorError, TimeoutError) as err:
            raise GatewayApiError(
                f"Cannot read gateway add-on information: {err}"
            ) from err

        state = getattr(info.state, "value", info.state)
        return {
            "options": info.options,
            "state": str(state),
            "version": info.version,
            "name": info.name,
        }

    async def set_options(self, values: dict[str, Any]) -> None:
        """Merge changes into the complete current add-on options."""
        info = await self.get_info()
        current = info.get("options")
        if not isinstance(current, dict) or not current:
            raise GatewayApiError(
                "Cannot safely update gateway options: Supervisor did not return "
                "the current add-on options"
            )
        merged = {**current, **values}
        try:
            async with asyncio.timeout(20):
                await self._client.addons.set_addon_options(
                    self.app_slug, AddonsOptions(config=merged)
                )
        except (SupervisorError, TimeoutError) as err:
            raise GatewayApiError(
                f"Cannot update gateway add-on options: {err}"
            ) from err

    async def restart(self) -> None:
        """Restart the gateway add-on."""
        try:
            # Supervisor restarts can take longer than a normal API request.
            await self._client.addons.restart_addon(self.app_slug)
        except SupervisorError as err:
            raise GatewayApiError(f"Cannot restart gateway add-on: {err}") from err

    async def get_logs(self) -> str:
        """Read logs when the Home Assistant-bundled client supports app logs."""
        addon_logs = getattr(self._client.addons, "addon_logs", None)
        if addon_logs is None:
            # Older Home Assistant releases bundle aiohasupervisor versions
            # without an add-on log method. Do not fall back to deprecated
            # direct HTTP requests with SUPERVISOR_TOKEN.
            return ""

        try:
            from aiohasupervisor.models import LogsOptions
        except ImportError:
            return ""

        try:
            async with asyncio.timeout(30):
                stream = await addon_logs(
                    self.app_slug, LogsOptions(no_colors=True), latest=True
                )
                async with aclosing(stream):
                    return "".join([line async for line in stream])
        except (SupervisorError, TimeoutError) as err:
            raise GatewayApiError(f"Cannot read gateway logs: {err}") from err

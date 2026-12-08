"""Limita el cliente de LG Wash Monitor a consultas directas de ThinQ."""

from urllib.parse import quote

from thinqconnect.thinq_api import ThinQApi


class ThinQSoloLectura(ThinQApi):
    async def async_request(self, method, endpoint, **kwargs):
        # Un redireccionamiento no debe reenviar credenciales ni repetir la consulta.
        if method != "GET":
            raise ValueError("La integración ThinQ solo admite consultas.")
        kwargs["allow_redirects"] = False
        return await super().async_request(method, endpoint, **kwargs)

    async def async_get_device_status(self, device_id, timeout=15):
        if not isinstance(device_id, str) or device_id in ("", ".", ".."):
            raise ValueError("Identificador de dispositivo no válido.")
        return await super().async_get_device_status(quote(device_id, safe=""), timeout)

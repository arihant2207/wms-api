from rest_framework.exceptions import APIException, ErrorDetail
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler


class WarehouseAPIError(APIException):
    """Structured API error carrying HTTP status, error code, and field errors."""

    def __init__(
        self,
        message: str,
        code: str,
        status_code: int = 400,
        fields: dict[str, list[str]] | None = None,
    ):
        self.status_code = status_code
        self.default_code = code
        self.detail = message
        self.fields = fields or {}


def _normalize_fields(data: dict) -> dict[str, list[str]]:
    fields: dict[str, list[str]] = {}
    for key, value in data.items():
        if key in ("detail", "code", "messages", "non_field_errors"):
            continue
        if isinstance(value, list):
            fields[key] = [str(item) for item in value]
        elif isinstance(value, dict):
            for sub_key, sub_val in value.items():
                sub_list = sub_val if isinstance(sub_val, list) else [sub_val]
                fields[f"{key}.{sub_key}"] = [str(item) for item in sub_list]
        else:
            fields[key] = [str(value)]
    return fields


def custom_exception_handler(exc, context):
    """Return all API errors in the standard {code, message, fields} envelope."""
    if isinstance(exc, WarehouseAPIError):
        return Response(
            {
                "code": str(exc.default_code),
                "message": str(exc.detail),
                "fields": exc.fields,
            },
            status=exc.status_code,
        )

    response = drf_exception_handler(exc, context)
    if response is None:
        return None

    code = getattr(exc, "default_code", "error")
    if isinstance(exc, APIException) and isinstance(exc.detail, ErrorDetail):
        code = exc.detail.code or code

    message = "Request failed."
    fields: dict[str, list[str]] = {}

    data = response.data
    if isinstance(data, dict):
        if "code" in data and isinstance(data["code"], (str, ErrorDetail)):
            code = str(data["code"])
        if "detail" in data:
            message = str(data["detail"])
        elif "non_field_errors" in data:
            nfe = data["non_field_errors"]
            message = str(nfe[0]) if isinstance(nfe, list) and nfe else str(nfe)
        else:
            message = "Validation failed."
        fields = _normalize_fields(data)
    elif isinstance(data, list):
        message = str(data[0]) if data else message
    elif data is not None:
        message = str(data)

    response.data = {
        "code": str(code),
        "message": message,
        "fields": fields,
    }
    return response


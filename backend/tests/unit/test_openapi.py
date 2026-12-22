from cuadro_mando.openapi import openapi_schema


def test_exporta_el_esquema_sin_servicios() -> None:
    schema = openapi_schema()

    assert schema["info"]["title"] == "Cuadro de mando"
    assert "/api/v1/info" in schema["paths"]
    assert "ErrorResponse" in schema["components"]["schemas"]

package http

import (
	_ "embed"
	"net/http"

	"github.com/labstack/echo/v4"
)

//go:embed swagger.html
var swaggerHTML []byte

func registerSwaggerRoutes(router *echo.Echo, specPath string) {
	router.GET("/swagger", func(c echo.Context) error {
		return c.Redirect(http.StatusMovedPermanently, "/swagger/index.html")
	})

	router.GET("/swagger/index.html", func(c echo.Context) error {
		return c.HTMLBlob(http.StatusOK, swaggerHTML)
	})

	router.GET("/swagger/openapi.yaml", func(c echo.Context) error {
		return c.File(specPath)
	})
}

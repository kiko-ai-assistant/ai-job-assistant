package http

import (
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"testing"

	"github.com/labstack/echo/v4"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
)

func TestSwaggerRoutes(t *testing.T) {
	specPath := filepath.Join("..", "..", "..", "..", "..", "..", "contracts", "openapi", "bundled", "openapi.yaml")
	router := NewRouter(nil, nil, slog.New(slog.NewTextHandler(io.Discard, nil)), specPath).InitRoutes()

	t.Run("redirects /swagger to index.html", func(t *testing.T) {
		req := httptest.NewRequest(http.MethodGet, "/swagger", nil)
		rec := httptest.NewRecorder()
		router.ServeHTTP(rec, req)

		assert.Equal(t, http.StatusMovedPermanently, rec.Code)
		assert.Equal(t, "/swagger/index.html", rec.Header().Get("Location"))
	})

	t.Run("serves swagger ui html", func(t *testing.T) {
		req := httptest.NewRequest(http.MethodGet, "/swagger/index.html", nil)
		rec := httptest.NewRecorder()
		router.ServeHTTP(rec, req)

		require.Equal(t, http.StatusOK, rec.Code)
		assert.Equal(t, echo.MIMETextHTML+"; charset=UTF-8", rec.Header().Get(echo.HeaderContentType))
		assert.Contains(t, rec.Body.String(), "/swagger/openapi.yaml")
	})

	t.Run("serves bundled openapi yaml", func(t *testing.T) {
		req := httptest.NewRequest(http.MethodGet, "/swagger/openapi.yaml", nil)
		rec := httptest.NewRecorder()
		router.ServeHTTP(rec, req)

		require.Equal(t, http.StatusOK, rec.Code)
		assert.Contains(t, rec.Body.String(), "openapi: 3.0.3")
		assert.Contains(t, rec.Body.String(), "operationId: updateUser")
	})
}

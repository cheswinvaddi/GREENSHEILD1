"""Expected product and raster-window errors exposed as HTTP responses."""


class ProductNotFound(Exception):
    """A requested, supported data product is not available."""


class ProductReadError(Exception):
    """A product exists but cannot be read or validated."""


class DatabaseUnavailable(Exception):
    """The database-backed API cannot obtain a database session."""


class RasterWindowOutOfBounds(Exception):
    """A requested raster window does not intersect the source raster."""


class RasterWindowTooLarge(Exception):
    """A requested raster window exceeds the configured pixel limit."""

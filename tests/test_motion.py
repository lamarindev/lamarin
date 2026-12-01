"""Gerakan harus per elemen, bukan lompat satu layar sekali."""

from lamarin.human import Human


class FakeMouse:
    def __init__(self) -> None:
        self.wheels: list[int] = []
        self.moves: list[tuple] = []
        self.clicks: list[tuple] = []

    def wheel(self, x: int, y: int) -> None:
        self.wheels.append(y)

    def move(self, x: float, y: float, steps: int = 1) -> None:
        self.moves.append((x, y, steps))

    def click(self, x: float, y: float) -> None:
        self.clicks.append((x, y))


class FakePage:
    def __init__(self, height: int = 900) -> None:
        self.mouse = FakeMouse()
        self.viewport_size = {"width": 1280, "height": height}


class FakeLocator:
    def __init__(self, page: FakePage, box: dict | None) -> None:
        self.page = page
        self._box = box

    def bounding_box(self):
        return self._box

    def is_visible(self, timeout: int | None = None) -> bool:
        return True


def human() -> Human:
    return Human(min_delay=0, max_delay=0, seed=7)


def test_baca_halaman_bertahap():
    page = FakePage()
    human().read_page(page)
    assert len(page.mouse.wheels) >= 4
    assert all(abs(delta) <= 220 for delta in page.mouse.wheels)


def test_scroll_ke_elemen_di_bawah():
    page = FakePage(height=900)
    locator = FakeLocator(page, {"y": 2400, "height": 40})
    human().scroll_to(locator)
    assert page.mouse.wheels
    assert all(0 < delta <= 200 for delta in page.mouse.wheels)
    assert len(page.mouse.wheels) >= 2
    assert sum(page.mouse.wheels) > 1000


def test_elemen_sudah_terlihat_tidak_digeser():
    page = FakePage(height=900)
    locator = FakeLocator(page, {"y": 300, "height": 40})
    human().scroll_to(locator)
    assert page.mouse.wheels == []


def test_scroll_ke_elemen_di_atas():
    page = FakePage(height=900)
    locator = FakeLocator(page, {"y": -1200, "height": 40})
    human().scroll_to(locator)
    assert page.mouse.wheels
    assert all(delta < 0 for delta in page.mouse.wheels)


def test_klik_menyetir_scroll_per_elemen():
    page = FakePage(height=900)
    locator = FakeLocator(page, {"y": 1800, "height": 40, "x": 100, "width": 80})
    human().click(locator)
    assert page.mouse.wheels
    assert all(abs(delta) <= 200 for delta in page.mouse.wheels)
    assert page.mouse.clicks


def test_nudge_kecil():
    page = FakePage()
    human().nudge(page)
    assert page.mouse.wheels
    assert all(abs(delta) <= 70 for delta in page.mouse.wheels)


def test_scroll_biasa_tidak_per_layar():
    page = FakePage()
    human().scroll(page, 3)
    assert len(page.mouse.wheels) == 3
    assert all(120 <= delta <= 260 for delta in page.mouse.wheels)

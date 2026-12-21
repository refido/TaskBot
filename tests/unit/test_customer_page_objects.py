from __future__ import annotations

import pytest
from playwright.sync_api import Page, expect

from src.shared.customer_workflow import CustomerUpdateData
from src.web_automation.dialogs.update_confirmation_modal import UpdateConfirmationModal
from src.web_automation.dialogs.update_required_modal import UpdateRequiredModal
from src.web_automation.dialogs.update_success_modal import UpdateSuccessModal
from src.web_automation.pages.consent_page import ConsentPage
from src.web_automation.pages.customer_update_page import CustomerUpdatePage


class FakeLocator:
    def __init__(self, name: object, page) -> None:
        self.name = name
        self.page = page
        self.clicks = 0
        self.fills: list[str] = []

    def count(self) -> int:
        return 1

    def nth(self, _index: int):
        return self

    def is_visible(self, **_kwargs) -> bool:
        return True

    def wait_for(self, **_kwargs) -> None:
        return None

    def click(self, **_kwargs) -> None:
        self.clicks += 1

    def fill(self, value: str) -> None:
        self.fills.append(value)

    def filter(self, **_kwargs):
        return self

    def get_by_role(self, role: str, *, name=None, exact=None):
        return self.page.get_by_role(role, name=name, exact=exact)

    def get_by_text(self, text):
        return self.page.get_by_text(text)


class FakePage:
    def __init__(self) -> None:
        self.locators: dict[tuple[object, ...], FakeLocator] = {}
        self.role_queries: list[tuple[str, object, bool | None]] = []

    def _get(self, key):
        return self.locators.setdefault(key, FakeLocator(key, self))

    def get_by_test_id(self, test_id: str):
        return self._get(("test_id", test_id))

    def get_by_role(self, role: str, *, name=None, exact=None):
        self.role_queries.append((role, name, exact))
        return self._get(("role", role, name, exact))

    def get_by_text(self, text):
        return self._get(("text", str(text)))


def test_customer_update_form_maps_fields_and_submits_exactly_once():
    page = FakePage()
    customer = CustomerUpdateData(
        nik="3573051412869999",
        city="KOTA MALANG",
        birth_day=11,
        birth_month=8,
        birth_year=1972,
    )

    CustomerUpdatePage(page).fill_and_submit(customer)

    assert page.get_by_test_id("input-component").fills == ["KOTA MALANG"]
    option_names = [
        name for role, name, _exact in page.role_queries if role == "option"
    ]
    assert option_names == ["11", "Agustus", "1972"]
    assert page.get_by_test_id("btnSubmitUpdate").clicks == 1
    assert not any(
        name == "YA, Perbarui DATA PELANGGAN"
        for _role, name, _exact in page.role_queries
    )


def test_update_confirmation_clicks_once_without_assuming_the_next_state():
    page = FakePage()

    UpdateConfirmationModal(page).confirm_once()

    button = page.get_by_role("button", name="YA, Perbarui DATA PELANGGAN", exact=True)
    assert button.clicks == 1
    assert not any(
        name == "KEMBALI KE HALAMAN UTAMA" for _role, name, _exact in page.role_queries
    )


def test_consent_clicks_selanjutnya_exactly_once():
    page = FakePage()

    ConsentPage(page).continue_()

    button = page.get_by_role("button", name="SELANJUTNYA", exact=True)
    assert button.clicks == 1


def test_update_required_opens_form_once_without_using_nanti_action():
    page = FakePage()

    UpdateRequiredModal(page).open_update_form()

    action = page.get_by_role("button", name=UpdateRequiredModal._ACTION, exact=None)
    assert action.clicks == 1
    assert not any(
        isinstance(name, str) and "NANTI" in name.upper()
        for _role, name, _exact in page.role_queries
    )


def test_update_success_returns_home_once():
    page = FakePage()

    UpdateSuccessModal(page).return_home()

    button = page.get_by_role("button", name="KEMBALI KE HALAMAN UTAMA", exact=True)
    assert button.clicks == 1


@pytest.mark.parametrize("remaining_form", ["hidden", "detached"])
def test_browser_update_form_maps_state_and_submits_once(
    synthetic_page: Page, remaining_form: str
) -> None:
    page = synthetic_page
    page.set_content(
        """
        <form>
          <h1>Lengkapi Data Pelanggan di Formulir</h1>
          <input aria-label="Kota" data-testid="input-component">
          <input type="search" aria-label="Tgl" readonly>
          <div role="listbox" hidden>
            <button type="button" role="option">21</button>
            <button type="button" role="option">1</button>
          </div>
          <input type="search" aria-label="Bln" readonly>
          <div role="listbox" hidden>
            <button type="button" role="option">Agustus</button>
          </div>
          <input type="search" aria-label="Thn" readonly>
          <div role="listbox" hidden>
            <button type="button" role="option">2000</button>
          </div>
          <button data-testid="btnSubmitUpdate">Perbarui</button>
        </form>
        <section role="dialog" hidden>
          <p>Pastikan semua data sudah benar</p>
          <output id="submitted"></output>
          <button id="confirm">YA, Perbarui DATA PELANGGAN</button>
        </section>
        <script>
          window.actions = [];
          const form = document.querySelector('form');
          for (const field of form.querySelectorAll('[type=search]')) {
            const list = field.nextElementSibling;
            field.onclick = () => { list.hidden = false; };
            for (const option of list.children) {
              option.onclick = () => {
                field.value = option.textContent;
                window.actions.push(option.textContent);
                list.hidden = true;
              };
            }
          }
          form.onsubmit = event => {
            event.preventDefault();
            window.actions.push('submit');
            document.querySelector('#submitted').textContent =
              Array.from(form.querySelectorAll('input'), input => input.value).join('/');
            form.hidden = true;
            document.querySelector('[role=dialog]').hidden = false;
          };
          document.querySelector('#confirm').onclick = () => window.actions.push('confirm');
        </script>
        """
    )
    customer = CustomerUpdateData(
        nik="0000000000000000",
        city="KOTA UJI",
        birth_day=1,
        birth_month=8,
        birth_year=2000,
    )
    form = CustomerUpdatePage(page)
    assert form.is_visible()

    form.fill_and_submit(customer)

    expect(page.get_by_role("dialog")).to_be_visible()
    expect(page.locator("#submitted")).to_have_text("KOTA UJI/1/Agustus/2000")
    if remaining_form == "detached":
        page.locator("form").evaluate("(form) => form.remove()")
    assert not form.is_visible()
    with pytest.raises(RuntimeError, match="Customer update form is not visible"):
        form.fill_and_submit(customer)
    assert page.evaluate("window.actions") == ["1", "Agustus", "2000", "submit"]

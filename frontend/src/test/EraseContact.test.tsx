import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ContactRow } from "../api/types";
import { EraseContact } from "../views/Customers";
import { mockFetch, renderWithProviders } from "./render";

afterEach(() => vi.unstubAllGlobals());

const RAVI: ContactRow = { id: 12, company_id: 3, full_name: "Ravi Kumar", email: "ravi@acme.example", phone: "+91 98765 43210", title: null, erased_at: null };

describe("erasing a contact's personal data (DPDP)", () => {
  it("needs a reason and the typed name before it sends anything", async () => {
    const calls = mockFetch({ status: 200, body: { contact: { ...RAVI, erased_at: "2026-11-28T10:00:00Z" }, scrubbed: { "support_tickets.description": 2 } } });
    const onClose = vi.fn();
    renderWithProviders(<EraseContact contact={RAVI} companyId="3" onClose={onClose} />);
    const erase = screen.getByRole("button", { name: "Erase personal data" });
    expect(erase).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Why"), "Customer asked, ticket TCK-1042");
    await userEvent.type(screen.getByLabelText('Type "Ravi Kumar" to confirm'), "ravi");
    expect(erase).toBeDisabled();                               // not the full name
    await userEvent.type(screen.getByLabelText('Type "Ravi Kumar" to confirm'), "  kumar");
    expect(erase).toBeEnabled();                                // case and spacing do not matter
    await userEvent.click(erase);
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(calls[0]?.url).toBe("/api/v1/contacts/12/erase");
    expect(JSON.parse(String(calls[0]?.init.body))).toEqual({ reason: "Customer asked, ticket TCK-1042", confirm_name: "ravi  kumar" });
  });
});

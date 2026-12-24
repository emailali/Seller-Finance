"use client";

import { Plus } from "lucide-react";
import { useId, useState } from "react";
import { Segmented } from "@/components/shared/segmented";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { MARKETPLACE_LABEL, type MarketplaceAccount } from "@/lib/types";

type Seller = MarketplaceAccount["marketplace"];

interface AccountPickerProps {
  accounts: MarketplaceAccount[];
  value: string;
  onChange: (id: string) => void;
  onAdd: (marketplace: Seller, name: string) => Promise<void>;
}

/** Which marketplace account the files are from. Adds the first one, or another one, in place. */
export function AccountPicker({ accounts, value, onChange, onAdd }: AccountPickerProps) {
  const id = useId();
  const [adding, setAdding] = useState(false);
  const [marketplace, setMarketplace] = useState<Seller>("amazon_ae");
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const showForm = adding || accounts.length === 0;

  async function add(event: React.FormEvent) {
    event.preventDefault();
    if (saving) return;
    if (!name.trim()) return setError("Give the account a name.");
    setSaving(true);
    setError(null);
    try {
      await onAdd(marketplace, name.trim());
      setName("");
      setAdding(false);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not add it.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-3">
      {accounts.length > 0 && (
        <div>
          <Label htmlFor={`${id}-account`} className="mb-1.5">Marketplace account</Label>
          <div className="flex flex-wrap gap-2">
            <Select value={value} onValueChange={onChange}>
              <SelectTrigger id={`${id}-account`} className="w-full sm:w-80">
                <SelectValue placeholder="Choose the account" />
              </SelectTrigger>
              <SelectContent>
                {accounts.map((account) => (
                  <SelectItem key={account.id} value={account.id}>
                    {MARKETPLACE_LABEL[account.marketplace]}: {account.display_name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            {!adding && (
              <Button variant="outline" onClick={() => setAdding(true)}>
                <Plus aria-hidden /> Add an account
              </Button>
            )}
          </div>
        </div>
      )}
      {showForm && (
        <form
          onSubmit={add} noValidate aria-label="Add a marketplace account"
          className="space-y-3 rounded-lg border bg-subtle/50 p-4"
        >
          <p className="text-sm">
            {accounts.length === 0
              ? "First add the marketplace account that your files come from."
              : "Add another marketplace account."}
          </p>
          <Segmented
            label="Marketplace of the new account" value={marketplace} onValueChange={setMarketplace}
            options={[
              { value: "amazon_ae", label: MARKETPLACE_LABEL.amazon_ae },
              { value: "noon", label: MARKETPLACE_LABEL.noon },
            ]}
          />
          <div>
            <Label htmlFor={`${id}-name`} className="mb-1.5">Account name</Label>
            <Input
              id={`${id}-name`} value={name} maxLength={100} autoComplete="off" placeholder="Main shop"
              onChange={(event) => setName(event.target.value)} className="sm:w-80"
              {...(error && { "aria-invalid": true, "aria-describedby": `${id}-error` })}
            />
            {error && <p id={`${id}-error`} role="alert" className="mt-1 text-xs text-status-discrepancy-ink">{error}</p>}
          </div>
          <div className="flex gap-2">
            <Button type="submit" variant="outline" aria-disabled={saving}>Add account</Button>
            {accounts.length > 0 && <Button variant="ghost" onClick={() => setAdding(false)}>Cancel</Button>}
          </div>
        </form>
      )}
    </div>
  );
}

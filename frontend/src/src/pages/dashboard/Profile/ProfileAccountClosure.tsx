import { useState } from "react";
import { deleteMyAccount } from "@/api/auth/users";
import { getWallet, type Wallet } from "@/api/finance";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { toast } from "sonner";

export function ProfileAccountClosure({ isSuperuser }: { isSuperuser?: boolean }) {
  const [closureWallet, setClosureWallet] = useState<Wallet | null>(null)
  const [closureOpen, setClosureOpen] = useState(false)
  const [closureConfirmed, setClosureConfirmed] = useState(false)
  const [closureBusy, setClosureBusy] = useState(false)

  const openClosure = async () => {
    setClosureBusy(true)
    try {
      setClosureWallet(await getWallet())
      setClosureConfirmed(false)
      setClosureOpen(true)
    } catch {
      toast.error("Could not load your wallet. Try again before closing your account.")
    } finally {
      setClosureBusy(false)
    }
  }

  const confirmClosure = async () => {
    setClosureBusy(true)
    try {
      await deleteMyAccount()
      setClosureOpen(false)
      window.dispatchEvent(new Event("auth:unauthorized"))
      toast.success("Account closure requested.")
    } catch {
      toast.error("Could not close the account. Please try again.")
    } finally {
      setClosureBusy(false)
    }
  }

  return (
    <>
      {!isSuperuser && (
        <Card className="space-y-3 p-5">
          <h2 className="text-lg font-semibold">Close account</h2>
          <Button variant="destructive" disabled={closureBusy} onClick={() => void openClosure()}>
            Close account
          </Button>
        </Card>
      )}
      <Dialog open={closureOpen} onOpenChange={setClosureOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Close your account?</DialogTitle>
            <DialogDescription>
              Your account will be blocked. Remaining funds, including later payments for submitted
              work, will be transferred to the platform after outstanding obligations are settled.
              Campaigns will be paused and submitted work will be retained for its retention period.
              We will attempt to close your connected Stripe account after its payouts settle.
              If a payout fails, an administrator may contact you using your Stripe contact details.
            </DialogDescription>
          </DialogHeader>
          {closureWallet && (
            <div className="text-sm">
              <p>Available: {closureWallet.available_balance} PLN</p>
              <p>Locked: {closureWallet.locked_balance} PLN</p>
              <p>The final amount may change as pending work and payments are settled.</p>
            </div>
          )}
          <label className="flex items-start gap-2 text-sm">
            <input
              type="checkbox"
              checked={closureConfirmed}
              onChange={(event) => setClosureConfirmed(event.target.checked)}
            />
            I understand and agree to transfer the remaining funds to the platform.
          </label>
          <DialogFooter>
            <Button variant="outline" onClick={() => setClosureOpen(false)}>Cancel</Button>
            <Button variant="destructive" disabled={!closureConfirmed || closureBusy} onClick={() => void confirmClosure()}>
              {closureBusy ? "Closing..." : "Confirm account closure"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

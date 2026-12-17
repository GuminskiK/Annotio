import { useRef, useState } from "react"
import { Button } from "@/components/ui/button"
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Card } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { PasswordInput } from "@/components/custom/PasswordInput"
import { addMyRole, deleteMyAccount, updateUser, type BusinessRole } from "@/api/auth/users"
import { getWallet, type Wallet } from "@/api/finance"
import { enable2FA, disable2FA, setup2FA } from "@/api/auth/totp" // Zakładamy osobny moduł API
import { toast } from "sonner"
import { cn } from "@/lib/utils"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from "@/components/ui/dialog"
import { QRCodeSVG } from "qrcode.react" // Opcjonalnie do generowania QR po stronie klienta z otpauth URI
import { useAuth } from "@/context/AuthContext"
import { Check, Copy } from "lucide-react"
import { PasswordRequirements, passwordRequirements } from "@/components/custom/PasswordRequirements"
export default function ProfileSettings() {
  const formRef = useRef<HTMLFormElement>(null)
  const { user, updateUser: updateAuthUser } = useAuth();
  const is_totp_enabled = user?.is_totp_enabled || false;

  // Stany formularza profilu
  const [errors, setErrors] = useState({ username: "", password: "", confirmPassword: "" })
  const [password, setPassword] = useState("")
  const strengthScore = passwordRequirements.filter((requirement) => requirement.test(password)).length

  // Stany procesu 2FA
  const [isTotpEnabledState, setIsTotpEnabledState] = useState(is_totp_enabled)
  const [isModalOpen, setIsModalOpen] = useState(false)
  const [totpStep, setTotpStep] = useState<"setup" | "disable" | "backup">("setup")
  const [qrCodeUri, setQrCodeUri] = useState<string>("")
  const [secretKey, setSecretKey] = useState<string>("")
  const [totpCode, setTotpCode] = useState("")
  const [isSubmitting2FA, setIsSubmitting2FA] = useState(false)
  const [backupCodes, setBackupCodes] = useState<string[]>([])
  const [codesCopied, setCodesCopied] = useState(false)
  const [roleUpdating, setRoleUpdating] = useState<BusinessRole | null>(null)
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

  const closeTwoFactorModal = () => {
    setIsModalOpen(false)
    setBackupCodes([])
    setCodesCopied(false)
    setTotpStep("setup")
  }


  // --- OBSŁUGA 2FA ---

  const handleStart2FASetup = async () => {
    try {
      // Pobieramy secret oraz url do QR
      const data = await setup2FA() 
      // Oczekujemy np. { secret: "ABC...", qr_code_uri: "otpauth://totp/..." }
      setQrCodeUri(data.qr_code_uri || data.totp_uri)
      setSecretKey(data.secret)
      setTotpStep("setup")
      setTotpCode("")
      setIsModalOpen(true)
    } catch (error) {
      console.error("2FA Setup failed:", error)
      toast.error("Could not generate two-factor authentication setup data.")
    }
  }

  const handleStart2FADisable = () => {
    setTotpStep("disable")
    setTotpCode("")
    setIsModalOpen(true)
  }

  const handleConfirm2FA = async () => {
    const validCode =
      totpStep === "setup"
        ? /^\d{6}$/.test(totpCode)
        : /^\d{6}$/.test(totpCode) || /^[A-Z0-9]{8}$/.test(totpCode);
    if (!validCode) {
      toast.error(
        totpStep === "setup"
          ? "Enter a valid 6-digit TOTP code."
          : "Enter a TOTP code or an 8-character backup code.",
      );
      return
    }

    setIsSubmitting2FA(true)

    try {
      if (totpStep === "setup") {
        const response = await enable2FA(totpCode)
        setIsTotpEnabledState(true)
        if (user) updateAuthUser({ ...user, is_totp_enabled: true })
        setBackupCodes(response.backup_codes || [])
        setCodesCopied(false)
        setTotpStep("backup")
        toast.success("Two-factor authentication has been enabled.")
      } else {
        await disable2FA(totpCode)
        setIsTotpEnabledState(false)
        if (user) updateAuthUser({ ...user, is_totp_enabled: false })
        toast.success("Two-factor authentication has been disabled.")
      }
      if (totpStep === "disable") {
        setIsModalOpen(false)
      }
    } catch (error: any) {
      console.error("2FA Action failed:", error)
      toast.error(error.response?.data?.detail || "Invalid two-factor authentication code. Try again.")
    } finally {
      setIsSubmitting2FA(false)
    }
  }

  // --- UPDATE PROFILU ---

  const handleProfileUpdate = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setErrors({ username: "", password: "", confirmPassword: "" })

    const formData = new FormData(event.currentTarget)
    const username = formData.get("username") as string
    const password = formData.get("password") as string
    const confirmPassword = formData.get("confirm-password") as string

    if (!username && !password) {
      toast.info("No changes were made.")
      return
    }

    let hasError = false
    const newErrors = { username: "", password: "", confirmPassword: "" }

    if (username) {
      if (!/^[a-zA-Z0-9]+$/.test(username)) {
        newErrors.username = "Username can contain only letters and numbers."
        hasError = true
      }
      if (username.length < 3 || username.length > 40) {
        newErrors.username = "Username must be between 3 and 40 characters."
        hasError = true
      }
    }

    if (password) {
      if (strengthScore < 5) {
        newErrors.password = "The password does not meet all security requirements."
        hasError = true
      }
      if (password !== confirmPassword) {
        newErrors.confirmPassword = "Passwords do not match."
        hasError = true
      }
    }

    if (hasError) {
      setErrors(newErrors)
      if (newErrors.confirmPassword) toast.error(newErrors.confirmPassword)
      return
    }

    const payload: { username?: string; plain_password?: string } = {}
    if (username) payload.username = username
    if (password) payload.plain_password = password

    toast.promise(updateUser(payload), {
      loading: "Aktualizowanie profilu...",
      success: () => {
        formRef.current?.reset()
        setPassword("")
        return "Profile updated successfully."
      },
      error: () => "Could not update the profile.",
    })
  }

  const handleReset = () => {
    setErrors({ username: "", password: "", confirmPassword: "" })
    setPassword("")
  }

  const handleAddBusinessRole = async (role: Exclude<BusinessRole, "worker">) => {
    if (!user || user.roles?.includes(role)) return
    setRoleUpdating(role)
    try {
      const updated = await addMyRole(role)
      updateAuthUser({ ...user, roles: updated.roles })
      toast.success(
        role === "auditor"
          ? "Auditor role added."
          : user.roles?.includes("auditor")
            ? "Requester role added."
            : "Requester and auditor roles added.",
      )
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Could not add the role.")
    } finally {
      setRoleUpdating(null)
    }
  }

  return (
    <div className="flex flex-col m-10 gap-10">
      <Card className="space-y-4 p-5">
        <div>
          <h2 className="text-lg font-semibold">Account roles</h2>
          <p className="mt-1 text-sm text-muted-foreground">
            You can add the auditor or requester role. Adding requester also adds auditor; these roles do not remove worker.
          </p>
        </div>
        <div className="flex flex-wrap gap-3">
          {([
            ["auditor", "Add auditor role"],
            ["requester", "Add requester role"],
          ] as const).map(([role, label]) => {
            const hasRole = user?.roles?.includes(role) ?? false
            return (
              <Button
                key={role}
                type="button"
                variant={hasRole ? "outline" : "default"}
                disabled={hasRole || roleUpdating !== null}
                onClick={() => void handleAddBusinessRole(role)}
              >
                {roleUpdating === role ? "Adding..." : hasRole ? `${label} — added` : label}
              </Button>
            )
          })}
        </div>
      </Card>
      <form ref={formRef} onSubmit={handleProfileUpdate} onReset={handleReset}>
        <FieldGroup className="space-y-2">
          <Field>
            <FieldLabel htmlFor="username">Name</FieldLabel>
            <Input
              id="username"
              name="username"
              placeholder="Jordan Lee"
              className={cn("w-full", errors.username && "border-destructive focus-visible:ring-destructive")}
            />
            {errors.username && <p className="text-sm text-destructive mt-1">{errors.username}</p>}
          </Field>

          <Field>
            <FieldLabel htmlFor="password">New Password</FieldLabel>
            <PasswordInput
              id="password"
              name="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className={cn(errors.password && "border-destructive focus-visible:ring-destructive")}
            />

            <PasswordRequirements password={password} inputId="password" />

            {errors.password && <p className="text-sm text-destructive mt-1">{errors.password}</p>}
          </Field>

          <Field>
            <FieldLabel htmlFor="confirm-password">Confirm Password</FieldLabel>
            <PasswordInput
              id="confirm-password"
              name="confirm-password"
              className={cn(errors.confirmPassword && "border-destructive focus-visible:ring-destructive")}
              disabled={!password}
            />
            {errors.confirmPassword && <p className="text-sm text-destructive mt-1">{errors.confirmPassword}</p>}
          </Field>

          <Field orientation="horizontal" className="flex gap-4">
            <Button type="reset" variant="outline">
              Reset
            </Button>
            <Button type="submit">Submit</Button>
          </Field>
        </FieldGroup>
      </form>

      {/* Two-factor authentication */}
      <div className="flex flex-row gap-4 justify-start items-center">
        {/* Usunięto max-w-md i mx-w-full */}
        <Card className="flex flex-col items-center w-full gap-4">
          <div className="font-medium text-center">
            Two-Factor Authentication (2FA):
            <span className={isTotpEnabledState ? " text-green-600 font-semibold" : " text-destructive font-semibold"}>
              {isTotpEnabledState ? " Enabled" : " Disabled"}
            </span>
          </div>

          <Button
            variant={isTotpEnabledState ? "destructive" : "default"}
            onClick={isTotpEnabledState ? handleStart2FADisable : handleStart2FASetup}
            className="w-full"
          >
            {isTotpEnabledState ? "Disable 2FA" : "Enable 2FA"}
          </Button>
        </Card>
      </div>

      {/* Two-factor authentication dialog */}
      {!user?.is_superuser && (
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
      <Dialog open={isModalOpen} onOpenChange={(open) => {
        if (open) {
          setIsModalOpen(true)
        } else {
          closeTwoFactorModal()
        }
      }}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>
              {totpStep === "setup" ? "Set up two-factor authentication" : totpStep === "backup" ? "Save backup codes" : "Disable 2FA"}
            </DialogTitle>
            <DialogDescription>
              {totpStep === "setup"
                ? "Scan the QR code with an authenticator app (such as Google Authenticator), then enter the generated code."
                : totpStep === "backup"
                  ? "Store these codes somewhere safe. They are shown only once and are not stored in your browser."
                  : "To confirm that you want to disable 2FA, enter the current code from your authenticator app or a backup code."}
            </DialogDescription>
          </DialogHeader>

          <div className="flex flex-col items-center gap-4 py-4">
            {totpStep === "setup" && qrCodeUri && (
              <div className="flex flex-col items-center gap-2 border p-4 rounded-lg bg-white">
                <QRCodeSVG value={qrCodeUri} size={180} />
                {secretKey && (
                  <p className="text-xs text-muted-foreground font-mono mt-2 break-all max-w-xs text-center">
                    Manual setup key: {secretKey}
                  </p>
                )}
              </div>
            )}

            {totpStep === "backup" ? (
              <div className="w-full space-y-4">
                <div className="grid grid-cols-2 gap-2 rounded-md border bg-muted/40 p-4 font-mono text-sm">
                  {backupCodes.map((backupCode) => <span key={backupCode}>{backupCode}</span>)}
                </div>
                <Button className="w-full" variant="outline" onClick={async () => {
                  await navigator.clipboard.writeText(backupCodes.join("\n"))
                  setCodesCopied(true)
                }}>
                  {codesCopied ? <Check className="mr-2 h-4 w-4" /> : <Copy className="mr-2 h-4 w-4" />}
                  {codesCopied ? "Copied" : "Copy all codes"}
                </Button>
              </div>
            ) : <Field className="w-full">
              <FieldLabel htmlFor="totp-code" className="text-center block">
                TOTP verification code
              </FieldLabel>
              <Input
                id="totp-code"
                type="text"
                inputMode={totpStep === "setup" ? "numeric" : "text"}
                maxLength={totpStep === "setup" ? 6 : 8}
                placeholder={totpStep === "setup" ? "123456" : "TOTP or backup code"}
                className="text-center text-lg tracking-widest font-mono"
                value={totpCode}
                onChange={(event) =>
                  setTotpCode(
                    totpStep === "setup"
                      ? event.target.value.replace(/\D/g, "")
                      : event.target.value.replace(/[^A-Za-z0-9]/g, "").toUpperCase(),
                  )
                }
              />
            </Field>}
          </div>

          <DialogFooter className="flex gap-2 sm:justify-end">
            <Button variant="outline" onClick={closeTwoFactorModal}>
              Close
            </Button>
            {totpStep !== "backup" && <Button
              onClick={handleConfirm2FA}
              disabled={
                !(
                  (totpStep === "setup" && /^\d{6}$/.test(totpCode)) ||
                  (totpStep === "disable" &&
                    (/^\d{6}$/.test(totpCode) || /^[A-Z0-9]{8}$/.test(totpCode)))
                ) || isSubmitting2FA
              }
              variant={totpStep === "disable" ? "destructive" : "default"}
            >
              {isSubmitting2FA ? "Verifying..." : totpStep === "setup" ? "Enable 2FA" : "Disable 2FA"}
            </Button>}
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
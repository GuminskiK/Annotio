import { useRef, useState } from "react"
import { Button } from "@/components/ui/button"
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Card } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { PasswordInput } from "@/components/custom/PasswordInput"
import { addMyRole, updateUser, type BusinessRole } from "@/api/auth/users"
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
      toast.error("Nie udało się wygenerować danych konfiguracji 2FA.")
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
          ? "Wprowadź poprawny 6-cyfrowy kod TOTP."
          : "Wprowadź kod TOTP lub 8-znakowy kod zapasowy.",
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
        toast.success("Weryfikacja dwuetapowa została pomyślnie włączona!")
      } else {
        await disable2FA(totpCode)
        setIsTotpEnabledState(false)
        if (user) updateAuthUser({ ...user, is_totp_enabled: false })
        toast.success("Weryfikacja dwuetapowa została wyłączona.")
      }
      if (totpStep === "disable") {
        setIsModalOpen(false)
      }
    } catch (error: any) {
      console.error("2FA Action failed:", error)
      toast.error(error.response?.data?.detail || "Niepoprawny kod 2FA. Spróbuj ponownie.")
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
      toast.info("Nie wprowadzono żadnych zmian.")
      return
    }

    let hasError = false
    const newErrors = { username: "", password: "", confirmPassword: "" }

    if (username) {
      if (!/^[a-zA-Z0-9]+$/.test(username)) {
        newErrors.username = "Nazwa użytkownika może zawierać tylko litery i cyfry."
        hasError = true
      }
      if (username.length < 3 || username.length > 40) {
        newErrors.username = "Nazwa użytkownika musi mieć od 3 do 40 znaków."
        hasError = true
      }
    }

    if (password) {
      if (strengthScore < 5) {
        newErrors.password = "Hasło nie spełnia wszystkich wymagań bezpieczeństwa."
        hasError = true
      }
      if (password !== confirmPassword) {
        newErrors.confirmPassword = "Hasła nie są identyczne."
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
        return "Profil zaktualizowany pomyślnie."
      },
      error: () => "Nie udało się zaktualizować profilu.",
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
      toast.success(role === "auditor" ? "Dodano rolę audytora." : "Dodano rolę zleceniodawcy.")
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Nie udało się dodać roli.")
    } finally {
      setRoleUpdating(null)
    }
  }

  return (
    <div className="flex flex-col m-10 gap-10">
      <Card className="space-y-4 p-5">
        <div>
          <h2 className="text-lg font-semibold">Role konta</h2>
          <p className="mt-1 text-sm text-muted-foreground">
            Możesz dodać rolę audytora lub zleceniodawcy. Role są dodatkowe i nie usuwają roli worker.
          </p>
        </div>
        <div className="flex flex-wrap gap-3">
          {([
            ["auditor", "Dodaj rolę auditor"],
            ["client", "Dodaj rolę requester"],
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
                {roleUpdating === role ? "Dodawanie..." : hasRole ? `${label} — dodano` : label}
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

      {/* SEKCJA KARTY 2FA */}
      <div className="flex flex-row gap-4 justify-start items-center">
        {/* Usunięto max-w-md i mx-w-full */}
        <Card className="flex flex-col items-center w-full gap-4">
          <div className="font-medium text-center">
            Two-Factor Authentication (2FA):
            <span className={isTotpEnabledState ? " text-green-600 font-semibold" : " text-destructive font-semibold"}>
              {isTotpEnabledState ? " Włączone" : " Wyłączone"}
            </span>
          </div>

          <Button
            variant={isTotpEnabledState ? "destructive" : "default"}
            onClick={isTotpEnabledState ? handleStart2FADisable : handleStart2FASetup}
            className="w-full"
          >
            {isTotpEnabledState ? "Wyłącz 2FA" : "Włącz 2FA"}
          </Button>
        </Card>
      </div>

      {/* MODAL / DIALOG DLA AKCJI 2FA */}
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
              {totpStep === "setup" ? "Konfiguracja Weryfikacji Dwuetapowej" : totpStep === "backup" ? "Zapisz kody zapasowe" : "Wyłączanie 2FA"}
            </DialogTitle>
            <DialogDescription>
              {totpStep === "setup"
                ? "Zeskanuj kod QR w aplikacji uwierzytelniającej (np. Google Authenticator), a następnie wprowadź wygenerowany kod."
                : totpStep === "backup"
                  ? "Zapisz te kody w bezpiecznym miejscu. Zostaną wyświetlone tylko raz i nie są przechowywane w przeglądarce."
                  : "Aby potwierdzić wyłączenie 2FA, wprowadź aktualny kod z aplikacji lub jednorazowy kod zapasowy."}
            </DialogDescription>
          </DialogHeader>

          <div className="flex flex-col items-center gap-4 py-4">
            {totpStep === "setup" && qrCodeUri && (
              <div className="flex flex-col items-center gap-2 border p-4 rounded-lg bg-white">
                <QRCodeSVG value={qrCodeUri} size={180} />
                {secretKey && (
                  <p className="text-xs text-muted-foreground font-mono mt-2 break-all max-w-xs text-center">
                    Klucz opcjonalny: {secretKey}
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
                  {codesCopied ? "Skopiowano" : "Kopiuj wszystkie kody"}
                </Button>
              </div>
            ) : <Field className="w-full">
              <FieldLabel htmlFor="totp-code" className="text-center block">
                Kod weryfikacyjny TOTP
              </FieldLabel>
              <Input
                id="totp-code"
                type="text"
                inputMode={totpStep === "setup" ? "numeric" : "text"}
                maxLength={totpStep === "setup" ? 6 : 8}
                placeholder={totpStep === "setup" ? "123456" : "Kod TOTP lub zapasowy"}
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
              Zamknij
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
              {isSubmitting2FA ? "Weryfikacja..." : totpStep === "setup" ? "Włącz 2FA" : "Wyłącz 2FA"}
            </Button>}
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
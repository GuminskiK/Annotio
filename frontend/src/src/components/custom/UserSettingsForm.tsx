import { useRef, useState } from "react"
import { toast } from "sonner"
import type { UserUpdateData } from "@/api/auth/types"
import { PasswordInput } from "@/components/custom/PasswordInput"
import { PasswordRequirements } from "@/components/custom/PasswordRequirements"
import { Button } from "@/components/ui/button"
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { cn } from "@/lib/utils"
import { userUpdatePayload, validateUserFields } from "@/lib/userValidation"

export function UserSettingsForm({ onUpdate }: {
  onUpdate: (payload: UserUpdateData) => Promise<unknown>
}) {
  const formRef = useRef<HTMLFormElement>(null)
  const [errors, setErrors] = useState({ username: "", password: "", confirmPassword: "" })
  const [password, setPassword] = useState("")

  const reset = () => {
    setErrors({ username: "", password: "", confirmPassword: "" })
    setPassword("")
  }

  const handleSubmit = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const formData = new FormData(event.currentTarget)
    const username = String(formData.get("username") || "")
    const enteredPassword = String(formData.get("password") || "")
    const confirmPassword = String(formData.get("confirm-password") || "")
    if (!username && !enteredPassword) {
      toast.info("No changes were made.")
      return
    }

    const newErrors = validateUserFields(username, enteredPassword, confirmPassword)
    setErrors(newErrors)
    if (Object.values(newErrors).some(Boolean)) {
      if (newErrors.confirmPassword) toast.error(newErrors.confirmPassword)
      return
    }

    const payload = userUpdatePayload(username, enteredPassword)
    toast.promise(onUpdate(payload), {
      loading: "Updating profile...",
      success: () => {
        formRef.current?.reset()
        reset()
        return "Profile updated successfully."
      },
      error: () => "Could not update the profile.",
    })
  }

  return (
    <form ref={formRef} onSubmit={handleSubmit} onReset={reset}>
      <FieldGroup className="space-y-2">
        <Field>
          <FieldLabel htmlFor="username">Name</FieldLabel>
          <Input id="username" name="username" placeholder="Jordan Lee"
            className={cn("w-full", errors.username && "border-destructive focus-visible:ring-destructive")} />
          {errors.username && <p className="text-sm text-destructive mt-1">{errors.username}</p>}
        </Field>
        <Field>
          <FieldLabel htmlFor="password">New Password</FieldLabel>
          <PasswordInput id="password" name="password" value={password}
            onChange={(event) => setPassword(event.target.value)}
            className={cn(errors.password && "border-destructive focus-visible:ring-destructive")} />
          <PasswordRequirements password={password} inputId="password" />
          {errors.password && <p className="text-sm text-destructive mt-1">{errors.password}</p>}
        </Field>
        <Field>
          <FieldLabel htmlFor="confirm-password">Confirm Password</FieldLabel>
          <PasswordInput id="confirm-password" name="confirm-password" disabled={!password}
            className={cn(errors.confirmPassword && "border-destructive focus-visible:ring-destructive")} />
          {errors.confirmPassword && <p className="text-sm text-destructive mt-1">{errors.confirmPassword}</p>}
        </Field>
        <Field orientation="horizontal" className="flex gap-4">
          <Button type="reset" variant="outline">Reset</Button>
          <Button type="submit">Submit</Button>
        </Field>
      </FieldGroup>
    </form>
  )
}

import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { Button } from "@/components/ui/button"
import { 
  Dialog, 
  DialogClose, 
  DialogContent, 
  DialogFooter, 
  DialogHeader, 
  DialogTitle, 
  DialogTrigger 
} from "@/components/ui/dialog"
import { Field, FieldGroup } from "@/components/ui/field"
import { Label } from "@/components/ui/label"
import { Input } from "@/components/ui/input"
import { PasswordInput } from "@/components/custom/PasswordInput"
import { passwordRequirements, validateUserFields } from "@/lib/userValidation"
import type { UserReadData, UserCreateData } from "@/api/auth/types" // Dodano UserCreateData
import { useEffect, useMemo, useState, useRef } from "react"
import { getAllUsers, createUser, setUserBlocked } from "@/api/auth/users"
import { useNavigate } from "react-router-dom"
import { toast } from "sonner"

export default function ManageUsers() {
  const [users, setUsers] = useState<UserReadData[]>([]);
  const [search, setSearch] = useState("");
  const [isLoading, setIsLoading] = useState(true);
  const navigate = useNavigate();

  // Ref dla formularza, by móc go łatwo zresetować
  const formRef = useRef<HTMLFormElement>(null);

  // Stany dla formularza dodawania użytkownika
  const [isDialogOpen, setIsDialogOpen] = useState(false); 
  const [errors, setErrors] = useState({ username: "", password: "", confirmPassword: "" });
  const [passwordValue, setPasswordValue] = useState("");

  const strengthScore = passwordRequirements.filter((requirement) => requirement.test(passwordValue)).length

  const getStrengthColor = (score: number) => {
    if (score === 0) return "bg-gray-200"
    if (score <= 2) return "bg-destructive"
    if (score <= 4) return "bg-yellow-500"
    return "bg-green-500"
  }

  useEffect(() => {
    fetchUsers();
  }, []);

  const fetchUsers = async () => {
    setIsLoading(true);
    try {
      const response = await getAllUsers();
      setUsers(response);
    } catch (error) {
      console.error(error);
      toast.error("Could not load the user list.");
    } finally {
      setIsLoading(false);
    }
  };

  const handleBlockToggle = async (user: UserReadData) => {
    try {
      const updated = await setUserBlocked(user.id, !user.is_blocked);
      setUsers((current) =>
        current.map((item) => item.id === updated.id ? { ...item, is_blocked: updated.is_blocked } : item),
      );
      toast.success(updated.is_blocked ? "The user has been blocked." : "The user has been unblocked.");
    } catch {
      toast.error("Could not update the user's block status.");
    }
  };

  const handleCreateUser = async (event: React.SubmitEvent) => {
    event.preventDefault()
    setErrors({ username: "", password: "", confirmPassword: "" })

    const formData = new FormData(event.currentTarget as HTMLFormElement)
    // Poprawiono klucz na "username" z "name"
    const username = formData.get("username") as string 
    const email = formData.get("email") as string
    const password = formData.get("password") as string
    const confirmPassword = formData.get("confirm-password") as string

    if (!username || !password) {
      toast.info("Fill in the required fields.")
      return
    }

    const newErrors = validateUserFields(username, password, confirmPassword)
    if (Object.values(newErrors).some(Boolean)) {
      setErrors(newErrors)
      return
    }

    // Dopasowanie do interfejsu UserCreateData
    const payload: UserCreateData = {
      username: username,
      email,
      plain_password: password
    }

    toast.promise(createUser(payload), {
      loading: "Creating user...",
      success: () => {
        handleReset();
        setIsDialogOpen(false); // Zamknięcie modala
        fetchUsers(); // Odświeżenie listy w tle
        return "User created successfully.";
      },
      error: () => "Could not create the user.",
    })
  }

  const handleReset = () => {
    formRef.current?.reset();
    setErrors({ username: "", password: "", confirmPassword: "" });
    setPasswordValue("");
  }

  // Zamknięcie modala czyści formularz
  const handleOpenChange = (open: boolean) => {
    setIsDialogOpen(open);
    if (!open) {
      handleReset();
    }
  }

  const filteredUsers = useMemo(() => {
    const query = search.trim().toLocaleLowerCase();
    if (!query) return users;
    return users.filter((user) =>
      user.username.toLocaleLowerCase().includes(query)
      || user.id.toLocaleLowerCase().includes(query),
    );
  }, [users, search]);

  return (
    <div className="flex flex-col h-full w-full text-left">
        <div className="text-2xl font-bold mb-4">Manage Users</div>
        <Input
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="Search by username or ID"
          aria-label="Search users"
          className="mb-4"
        />

        <div className="overflow-x-auto w-full">
          <Table className="w-full">
            <TableHeader>
              <TableRow>
                <TableHead>Avatar</TableHead>
                <TableHead>Username</TableHead>
                <TableHead>Is Superuser</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Is TOTP Enabled</TableHead>
                <TableHead className="text-right">Action</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {isLoading ? (
                <TableRow>
                  <TableCell colSpan={6} className="text-center py-4">
                    Loading users...
                  </TableCell>
                </TableRow>
              ) : filteredUsers.length === 0 ? (
                <TableRow>
                  <TableCell colSpan={6} className="text-center py-4">
                    {users.length === 0 ? "No active users found." : "No matching users."}
                  </TableCell>
                </TableRow>
              ) : (
                filteredUsers.map((user) => (
                  <TableRow key={user.id}>
                    <TableCell>
                      {user.avatar_url ? (
                        <img src={user.avatar_url} alt="Avatar" className="w-10 h-10 rounded-full" />
                      ) : (
                        <div className="w-10 h-10 rounded-full bg-gray-300 flex items-center justify-center">
                          <span className="text-xs font-bold">{user.username.charAt(0).toUpperCase()}</span>
                        </div>
                      )}
                    </TableCell>
                    <TableCell>
                      <div className="font-medium">{user.username}</div>
                      <div className="font-mono text-xs text-muted-foreground">{user.id}</div>
                    </TableCell>
                    <TableCell className="font-medium">{user.is_superuser ? 'Admin' : 'User'}</TableCell>
                    <TableCell className="font-medium">{user.is_blocked ? 'Blocked' : 'Active'}</TableCell>
                    <TableCell className="font-medium">{user.is_totp_enabled ? 'Enabled' : 'Disabled'}</TableCell>
                    <TableCell className="text-right">
                      <div className="flex flex-wrap justify-end gap-2">
                      <Button
                        variant={user.is_blocked ? "default" : "destructive"}
                        size="sm"
                        onClick={() => void handleBlockToggle(user)}
                      >
                        {user.is_blocked ? "Unblock" : "Block"}
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => navigate(`/user/settings/${user.id}`)}
                      >
                        Details
                      </Button>
                      </div>
                    </TableCell>
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
        </div>
        
        <Dialog open={isDialogOpen} onOpenChange={handleOpenChange}>
            <DialogTrigger asChild>
              <Button className="w-1/2 mt-5 sm:w-auto" variant="outline">Create User</Button>
            </DialogTrigger>
            <DialogContent className="sm:max-w-sm">
              <form ref={formRef} onSubmit={handleCreateUser}>
                <DialogHeader>
                  <DialogTitle>Create User</DialogTitle>
                </DialogHeader>
                <FieldGroup className="mt-4 space-y-4">
                  <Field>
                    <Label htmlFor="username">Username</Label>
                    <Input id="username" name="username" placeholder="Username" required />
                    {errors.username && <p className="text-xs text-destructive mt-1">{errors.username}</p>}
                  </Field>

                  <Field>
                    <Label htmlFor="email">Email</Label>
                    <Input id="email" name="email" type="email" placeholder="user@example.com" required />
                  </Field>
                  
                  <Field>
                    <Label htmlFor="password">Password</Label>
                    <PasswordInput 
                        id="password"
                        name="password"
                        required 
                        value={passwordValue}
                        onChange={(e) => setPasswordValue(e.target.value)}
                    />
                    
                    {/* Wskaźnik siły hasła */}
                    {passwordValue && (
                      <div className="flex gap-1 mt-2">
                        {[1, 2, 3, 4, 5].map((level) => (
                          <div
                            key={level}
                            className={`h-1.5 w-full rounded-full transition-colors ${
                              strengthScore >= level ? getStrengthColor(strengthScore) : "bg-gray-200"
                            }`}
                          />
                        ))}
                      </div>
                    )}
                    
                    {errors.password && <p className="text-xs text-destructive mt-1">{errors.password}</p>}
                  </Field>
                  
                  <Field>
                    <Label htmlFor="confirm-password">Confirm Password</Label>
                    <PasswordInput 
                        id="confirm-password"
                        name="confirm-password"
                        required 
                    />
                    {errors.confirmPassword && <p className="text-xs text-destructive mt-1">{errors.confirmPassword}</p>}
                  </Field>
                </FieldGroup>
                
                <DialogFooter className="mt-6">
                  <DialogClose asChild>
                    <Button type="button" variant="outline">Cancel</Button>
                  </DialogClose>
                  <Button type="submit">Create User</Button>
                </DialogFooter>
              </form>
            </DialogContent>
        </Dialog>
    </div>
  )
}
import { ApiKeysTable } from "@/components/custom/ApiKeysTable"
import { Button } from "@/components/ui/button"
import { Dialog, DialogClose, DialogContent, DialogFooter, DialogTrigger, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Field, FieldGroup } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { useEffect, useState } from "react"
import type { APIKey } from "@/api/auth/types"
import { getApiKeys, deleteApiKey, createApiKey } from "@/api/auth/apikeys"
import { useAuth } from "@/context/AuthContext"

export default function ProfileAPIKeys(){
  const { user } = useAuth();
  const canCreate = !user?.is_superuser && (user?.roles?.includes("requester") ?? false);
  const [apiKeys, setApiKeys] = useState<APIKey[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  
  const [isDialogOpen, setIsDialogOpen] = useState(false); 
  
  const [isResultDialogOpen, setIsResultDialogOpen] = useState(false);
  const [newlyGeneratedKey, setNewlyGeneratedKey] = useState<string | null>(null);

  useEffect(() => {
    fetchApiKeys();
  }, []);

  const fetchApiKeys = async () => {
    try {
      const response = await getApiKeys();
      setApiKeys(response);
    } catch (error) {
      console.error(error);
      setLoadError("Could not load API keys.");
    } finally {
      setIsLoading(false);
    }
  };

  const handleLogout = async (keyId: string) => {
    try {
      await deleteApiKey(keyId);
      setApiKeys((prevApiKeys) => 
        prevApiKeys.filter((apiKey) => apiKey.id !== keyId)
      );
    } catch (error) {
      console.error(error);
    }
  };

const handleCreateApiKey = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    
    // Keep a reference because the event's currentTarget is temporary.
    const form = e.currentTarget; 
    const formData = new FormData(form);
    const name = formData.get("name") as string;

    if (!name || name.trim() === "") return;

    try {
      const response = await createApiKey(name);
      
      const { key, ...newApiKeyData } = response;
      
      setApiKeys((prevApiKeys) => [...prevApiKeys, newApiKeyData]);
      setNewlyGeneratedKey(key);
      
      setIsDialogOpen(false);
      setIsResultDialogOpen(true);
      
      form.reset(); 
    } catch (error) {
      console.error(error);
    }
  };

  const copyToClipboard = () => {
    if (newlyGeneratedKey) {
      navigator.clipboard.writeText(newlyGeneratedKey);
    }
  };

  return (
    <div className="flex flex-col h-full w-full text-left">
        <div className="text-2xl font-bold mb-4">Your API Keys</div>

        <ApiKeysTable apiKeys={apiKeys} isLoading={isLoading} error={loadError} onDelete={handleLogout} />
        
        {!canCreate && <p className="text-sm text-muted-foreground mb-2">Only requester accounts can create API keys.</p>}
        <Dialog open={isDialogOpen} onOpenChange={setIsDialogOpen}>
          <DialogTrigger asChild>
            <Button className="w-[200px] mt-5" variant="outline" disabled={!canCreate}>Create API Key</Button>
          </DialogTrigger>
          <DialogContent className="sm:max-w-sm">
            <form onSubmit={handleCreateApiKey}>
              <DialogHeader>
                <DialogTitle>Create API Key</DialogTitle>
              </DialogHeader>
              <FieldGroup className="py-4">
                <Field>
                  <Label htmlFor="name-1">Name</Label>
                  <Input id="name-1" name="name" placeholder="e.g. My Python script" required />
                </Field>
              </FieldGroup>
              <DialogFooter>
                <DialogClose asChild>
                  <Button variant="outline" type="button">Cancel</Button>
                </DialogClose>
                <Button type="submit">Create API Key</Button>
              </DialogFooter>
            </form>
          </DialogContent>
        </Dialog>

        <Dialog 
          open={isResultDialogOpen} 
          onOpenChange={(open) => {
            setIsResultDialogOpen(open);
            if (!open) setNewlyGeneratedKey(null); // Czyścimy klucz z pamięci przy zamknięciu
          }}
        >
          <DialogContent className="sm:max-w-lg">
            <DialogHeader>
              <DialogTitle>API key generated</DialogTitle>
            </DialogHeader>
            <div className="flex flex-col space-y-4">
              <p className="text-sm font-medium text-red-500 my-3">
                Copy and store this key in a safe place. For security reasons, you will not be able to view it again.
              </p>
              <div className="flex items-center space-x-2 my-3">
                <Input 
                  readOnly 
                  value={newlyGeneratedKey || ""} 
                  className="font-mono text-sm" 
                />
                <Button type="button" onClick={copyToClipboard} variant="default">
                  Copy
                </Button>
              </div>
            </div>
            <DialogFooter className="py-2">
              <Button type="button" onClick={() => {
                setIsResultDialogOpen(false);
                setNewlyGeneratedKey(null);
              }}>
                Close & I have saved it
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
    </div>
  )
}
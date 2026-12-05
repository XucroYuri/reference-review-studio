import { useEffect } from 'react';
import { toast, Toaster } from 'sonner';

export default function OffscreenNotice({ text, onClose }: { text: string; onClose: () => void }) {
  useEffect(() => {
    const id = toast(text, { id: 'batch-order', duration: 3500, onAutoClose: onClose });
    return () => { toast.dismiss(id); };
  }, [text, onClose]);
  // The persistent inline status announces every result. This visual copy has no actions.
  return <div inert aria-hidden="true"><Toaster hotkey={[]} visibleToasts={1} className="order-notifications"
    position="bottom-right" toastOptions={{ unstyled: true }} /></div>;
}

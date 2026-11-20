import {
    createContext,
    useState,
    useEffect,
    useRef,
} from "react";

import type { ReactNode } from "react";

import CommonErrorDialog from "@/components/common/CommonErrorDialog";
import ConfirmDialog from "@/components/common/ConfirmDialog";
import { registerEmailConfirmationHandler, registerErrorHandler } from "@/api/errorDialogService";

interface ErrorContextType {
    showError: (message: string, title?: string) => void;
}

// Context exposes the same error dialog used by both React and API service code.
const errorDialogContext = createContext<ErrorContextType | undefined>(
    undefined
);

/** Error Dialog Provider declaration used across the frontend. */
export const ErrorDialogProvider = ({
    children,
}: {
    children: ReactNode;
}) => {

    // Provider-owned state keeps the dialog mounted once while its content changes per error.
    const [open, setOpen] = useState<boolean>(false);
    const [title, setTitle] = useState<string>("Error");
    const [message, setMessage] = useState<string>("");

    const pendingConfirmations = useRef<Array<(proceed: boolean) => void>>([]);
    const [confirmationOpen, setConfirmationOpen] = useState(false);

    const answerConfirmation = (proceed: boolean) => {
        pendingConfirmations.current.shift()?.(proceed);
        setConfirmationOpen(pendingConfirmations.current.length > 0);
    };

    // Publishes an error and opens the shared dialog with the requested title.
    const showError = (message: string, title = "Error") => {
        setTitle(title);
        setMessage(message);
        setOpen(true);
    };

    // Bridges the framework-independent service to this provider after mount.
    useEffect(() => {
        registerErrorHandler(showError);
        const queue = pendingConfirmations.current;
        registerEmailConfirmationHandler((resolve) => {
            queue.push(resolve);
            setConfirmationOpen(true);
        });
        return () => {
            registerEmailConfirmationHandler();
            queue.splice(0).forEach((resolve) => resolve(false));
        };
    }, []);

    return (
        <errorDialogContext.Provider value={{ showError }}>
            {children}
            <CommonErrorDialog
                open={open}
                title={title}
                message={message}
                onClose={() => setOpen(false)}
            />
            <ConfirmDialog
                open={confirmationOpen}
                title="Continue without email?"
                description="The email service could not confirm the notification. Your changes have not been saved. Do you want to save them without sending an email?"
                confirmLabel="Continue without email"
                onClose={() => answerConfirmation(false)}
                onConfirm={() => answerConfirmation(true)}
            />
        </errorDialogContext.Provider>
    );
};


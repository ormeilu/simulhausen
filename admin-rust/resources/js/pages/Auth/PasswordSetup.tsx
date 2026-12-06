import { Button, Callout, Input, Link } from '@fluxui-dev/react';
import { Form, Head } from '@inertiajs/react';
import { useEffect, useState } from 'react';

import AuthLayout from '@/layouts/AuthLayout';

export default function PasswordSetup() {
    const [token, setToken] = useState<string | null>(null);

    useEffect(() => {
        setToken(window.location.hash.slice(1));
    }, []);

    const valid = token !== null && /^[0-9a-f]{64}$/.test(token);

    return (
        <AuthLayout
            title="Set your password"
            description="Choose a password with at least 12 characters."
            footer={<Link href="/login">Back to sign in</Link>}
        >
            <Head title="Set your password" />

            {token !== null && !valid && (
                <Callout variant="danger" heading="Open the complete password link or ask for a new one." />
            )}
            {valid && (
                <Form
                    action="/password-setup"
                    method="post"
                    transform={(data) => ({ ...data, token })}
                    resetOnError={['password', 'password_confirmation']}
                    className="flex flex-col gap-5"
                >
                    {({ errors, processing }) => (
                        <>
                            {errors.token && <Callout variant="danger" heading={errors.token} />}
                            <Input
                                name="password"
                                type="password"
                                label="New password"
                                autoComplete="new-password"
                                minLength={12}
                                viewable
                                required
                            />
                            <Input
                                name="password_confirmation"
                                type="password"
                                label="Confirm password"
                                autoComplete="new-password"
                                minLength={12}
                                viewable
                                required
                            />
                            <Button type="submit" variant="primary" disabled={processing} className="w-full">
                                Set password
                            </Button>
                        </>
                    )}
                </Form>
            )}
        </AuthLayout>
    );
}

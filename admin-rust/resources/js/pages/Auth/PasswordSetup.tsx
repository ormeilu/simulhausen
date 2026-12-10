import PasswordInput from '@/components/PasswordInput';
import { serverMessage, t } from '@/i18n';
import { Button, Callout, Link } from '@fluxui-dev/react';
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
            title={t('Set your password')}
            description={t('Choose a password with at least 12 characters.')}
            footer={<Link href="/login">{t('Back to sign in')}</Link>}
        >
            <Head title={t('Set your password')} />

            {token !== null && !valid && (
                <Callout variant="danger" heading={t('Open the complete password link or ask for a new one.')} />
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
                            {errors.token && <Callout variant="danger" heading={serverMessage(errors.token)} />}
                            <PasswordInput
                                name="password"
                                label={t('New password')}
                                autoComplete="new-password"
                                minLength={12}

                                required
                            />
                            <PasswordInput
                                name="password_confirmation"
                                label={t('Confirm password')}
                                autoComplete="new-password"
                                minLength={12}

                                required
                            />
                            <Button type="submit" variant="primary" disabled={processing} className="w-full">
                                {t('Set password')}
                            </Button>
                        </>
                    )}
                </Form>
            )}
        </AuthLayout>
    );
}

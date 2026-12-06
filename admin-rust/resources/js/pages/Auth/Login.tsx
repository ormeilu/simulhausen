import { Button, Callout, Input, Text } from '@fluxui-dev/react';
import { Form, Head, usePage } from '@inertiajs/react';

import AuthLayout from '@/layouts/AuthLayout';

export default function Login({ oidcEnabled }: { oidcEnabled: boolean }) {
    const { errors, status } = usePage().props;

    return (
        <AuthLayout title="Sign in" description="Use the account provisioned by your administrator.">
            <Head title="Sign in" />

            {status && <Callout variant="success" heading={status} className="mb-5" />}
            {errors.sso && <Callout variant="danger" heading={errors.sso} className="mb-5" />}

            {oidcEnabled && (
                <Button href="/login/oidc" className="mb-6 w-full">
                    Sign in with single sign-on
                </Button>
            )}

            <Form action="/login" method="post" resetOnError={['password']} className="flex flex-col gap-5">
                {({ errors, processing }) => (
                    <>
                        {(errors.email || errors.password) && (
                            <Callout
                                variant="danger"
                                role="alert"
                                heading={errors.email || errors.password}
                                text="Contact your administrator if you need help with your account."
                            />
                        )}
                        <Input
                            name="email"
                            type="email"
                            label="Email"
                            autoComplete="username"
                            autoFocus={!oidcEnabled}
                            maxLength={255}
                            required
                        />
                        <Input
                            name="password"
                            type="password"
                            label="Password"
                            autoComplete="current-password"
                            viewable
                            required
                        />
                        <Button type="submit" variant="primary" disabled={processing} className="w-full">
                            Sign in
                        </Button>
                    </>
                )}
            </Form>

            {!oidcEnabled && (
                <div className="mt-6 border-t border-zinc-200 pt-4 dark:border-zinc-700">
                    <Text className="font-medium">Single sign-on (SSO)</Text>
                    <Text>SSO is unavailable. An administrator can configure OpenID Connect on this installation.</Text>
                </div>
            )}
        </AuthLayout>
    );
}

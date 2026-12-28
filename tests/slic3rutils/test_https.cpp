#include <boost/asio/buffer.hpp>
#include <boost/asio/io_context.hpp>
#include <boost/asio/ip/address.hpp>
#include <boost/asio/ip/tcp.hpp>
#include <boost/asio/read_until.hpp>
#include <boost/asio/ssl/context.hpp>
#include <boost/asio/ssl/stream.hpp>
#include <boost/asio/ssl/stream_base.hpp>
#include <boost/asio/write.hpp>
#include <boost/filesystem/path.hpp>
#include <boost/system/error_code.hpp>
#include <openssl/asn1.h>
#include <openssl/bio.h>
#include <openssl/evp.h>
#include <openssl/obj_mac.h>
#include <openssl/pem.h>
#include <openssl/rsa.h>
#include <openssl/ssl.h>
#include <openssl/tls1.h>
#include <openssl/x509.h>
#include <openssl/x509v3.h>

#include <fstream>
#include <memory>
#include <string>
#include <thread>
#include <utility>

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>
#include "slic3r/Utils/Http.hpp"
#include "test_utils.hpp"

using namespace Slic3r;
namespace net = boost::asio;
namespace ssl = net::ssl;
using net::ip::tcp;

namespace {

// Answers one HTTPS request on 127.0.0.1, then closes the connection without the TLS close message,
// as the small web servers of printers do. The answer has no Content-Length.
class TlsServer
{
public:
    explicit TlsServer(int key_bits, bool old_printer = false)
    {
        std::unique_ptr<EVP_PKEY, decltype(&EVP_PKEY_free)> key(EVP_RSA_gen(static_cast<unsigned int>(key_bits)), &EVP_PKEY_free);
        std::unique_ptr<X509, decltype(&X509_free)>         cert(X509_new(), &X509_free);
        X509_set_version(cert.get(), 2);
        ASN1_INTEGER_set(X509_get_serialNumber(cert.get()), 1);
        X509_gmtime_adj(X509_getm_notBefore(cert.get()), -3600);
        X509_gmtime_adj(X509_getm_notAfter(cert.get()), 3600);
        // Not X509_NAME*: a Windows header has a macro of that name.
        auto* name = X509_get_subject_name(cert.get());
        X509_NAME_add_entry_by_txt(name, "CN", MBSTRING_ASC, reinterpret_cast<const unsigned char*>("printer"), -1, -1, 0);
        X509_set_issuer_name(cert.get(), name);
        X509_set_pubkey(cert.get(), key.get());
        X509_EXTENSION* address = X509V3_EXT_conf_nid(nullptr, nullptr, NID_subject_alt_name, "IP:127.0.0.1");
        X509_add_ext(cert.get(), address, -1);
        X509_EXTENSION_free(address);
        REQUIRE(X509_sign(cert.get(), key.get(), old_printer ? EVP_sha1() : EVP_sha256()) > 0);

        SSL_CTX* ctx = m_context.native_handle();
        if (old_printer) {
            // Security level 0 lets the server offer what the client has to accept: with this key,
            // the Diffie-Hellman exchange has 1024 bits too.
            SSL_CTX_set_security_level(ctx, 0);
            SSL_CTX_set_max_proto_version(ctx, TLS1_2_VERSION);
            REQUIRE(SSL_CTX_set_cipher_list(ctx, "DHE-RSA-AES128-GCM-SHA256") == 1);
            SSL_CTX_set_dh_auto(ctx, 1);
        }
        REQUIRE(SSL_CTX_use_certificate(ctx, cert.get()) == 1);
        REQUIRE(SSL_CTX_use_PrivateKey(ctx, key.get()) == 1);

        std::unique_ptr<BIO, decltype(&BIO_free)> pem(BIO_new(BIO_s_mem()), &BIO_free);
        REQUIRE(PEM_write_bio_X509(pem.get(), cert.get()) == 1);
        char*      data = nullptr;
        const long size = BIO_get_mem_data(pem.get(), &data);
        m_certificate.assign(data, static_cast<size_t>(size));

        m_thread = std::thread([this] { serve(); });
    }

    ~TlsServer()
    {
        // Wakes the accept if no client came.
        boost::system::error_code ec;
        tcp::socket               wake{m_ioc};
        wake.connect(m_acceptor.local_endpoint(), ec);
        wake.close(ec);
        m_thread.join();
    }

    std::string        url() const { return "https://127.0.0.1:" + std::to_string(m_acceptor.local_endpoint().port()) + "/"; }
    const std::string& certificate() const { return m_certificate; }

private:
    void serve()
    {
        boost::system::error_code ec;
        ssl::stream<tcp::socket>  stream{m_ioc, m_context};
        m_acceptor.accept(stream.next_layer(), ec);
        if (!ec)
            stream.handshake(ssl::stream_base::server, ec);
        std::string request;
        if (!ec)
            net::read_until(stream, net::dynamic_buffer(request), "\r\n\r\n", ec);
        if (!ec)
            net::write(stream, net::buffer(std::string("HTTP/1.1 200 OK\r\nConnection: close\r\n\r\nhello")), ec);
    }

    net::io_context m_ioc;
    ssl::context    m_context{ssl::context::tls_server};
    tcp::acceptor   m_acceptor{m_ioc, {net::ip::make_address("127.0.0.1"), 0}};
    std::string     m_certificate;
    std::thread     m_thread;
};

struct Reply
{
    std::string body;
    std::string error;
    unsigned    status{0};
};

Reply get(Http http)
{
    Reply reply;
    http.timeout_max(20)
        .on_complete([&](std::string body, unsigned status) {
            reply.body   = std::move(body);
            reply.status = status;
        })
        .on_error([&](std::string, std::string error, unsigned status) {
            reply.error  = std::move(error);
            reply.status = status;
        })
        .perform_sync();
    return reply;
}

} // namespace

TEST_CASE("An HTTPS answer that ends without a TLS close message is complete", "[Http]")
{
    TlsServer   server{2048};
    const Reply reply = get(Http::get(server.url()));
    CHECK(reply.error == "");
    CHECK(reply.status == 200);
    CHECK(reply.body == "hello");
}

TEST_CASE("A printer with a 1024-bit key and a SHA-1 certificate can be reached over HTTPS", "[Http]")
{
    TlsServer   server{1024, true};
    const Reply reply = get(Http::get(server.url()));
    CHECK(reply.error == "");
    CHECK(reply.body == "hello");
}

TEST_CASE("A verified HTTPS request accepts only a certificate it trusts", "[Http]")
{
    TlsServer server{2048};
    Http      http = Http::get(server.url());
    http.tls_verify(true);

    SECTION("trusted")
    {
        ScopedTemporaryFile ca_file(".pem");
        std::ofstream(ca_file.string()) << server.certificate();
        http.ca_file(ca_file.string());
        const Reply reply = get(std::move(http));
        CHECK(reply.error == "");
        CHECK(reply.body == "hello");
    }
    SECTION("unknown")
    {
        const Reply reply = get(std::move(http));
        CHECK(reply.error != "");
        CHECK(reply.body == "");
    }
}
